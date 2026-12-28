"""Exercise idle exit, queued activation and uninterrupted downloads over TCP."""
import http.client
from http.server import BaseHTTPRequestHandler
from contextlib import contextmanager
from pathlib import Path
import select
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from idle_http import IdleHTTPServer
from portal_presence import Leases


@contextmanager
def held_writer(path):
    """Use a separate process so the fixture exercises an actual flock wait."""
    writer = subprocess.Popen([sys.executable, '-B', '-c', '''
import fcntl, sys
with open(sys.argv[1], 'a') as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    print('locked', flush=True)
    sys.stdin.buffer.read(1)
''', str(path.with_suffix('.lock'))], stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        if not select.select([writer.stdout], [], [], 3)[0] or writer.stdout.readline() != b'locked\n':
            raise AssertionError('Lease writer did not acquire its lock.')
        yield
    finally:
        if writer.poll() is None:
            writer.stdin.write(b'1'); writer.stdin.flush()
        try:
            writer.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            writer.kill(); writer.communicate()


class LeaseReadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'presence.json'
        self.leases = Leases(self.path, clock=lambda: 100., boot=lambda: 'test-boot')

    def test_absent_state_returns_inactive_without_creating_files(self):
        self.assertFalse(self.leases.read_if_available()['paused'])
        self.assertEqual(list(self.path.parent.iterdir()), [])

    def test_busy_writer_returns_unknown_even_before_its_first_state_write(self):
        with held_writer(self.path):
            self.assertIsNone(self.leases.read_if_available())
        self.assertFalse(self.leases.read_if_available()['paused'])

    def test_existing_state_without_its_lock_is_unknown(self):
        self.leases.change('a' * 32, True, True)
        self.path.with_suffix('.lock').unlink()
        self.assertIsNone(self.leases.read_if_available())

    def test_nonblocking_read_preserves_lease_and_default_read_still_waits(self):
        self.leases.change('a' * 32, True, True)
        result = []
        with held_writer(self.path):
            self.assertIsNone(self.leases.read_if_available())
            reader = threading.Thread(target=lambda: result.append(self.leases.read()))
            reader.start(); reader.join(.05)
            self.assertTrue(reader.is_alive())
            self.assertEqual(result, [])
        reader.join(1)
        self.assertFalse(reader.is_alive())
        self.assertTrue(result[0]['paused'])
        self.assertEqual(self.leases.read_if_available(), result[0])


class Request(BaseHTTPRequestHandler):
    entered = threading.Event()
    release = threading.Event()

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == '/download':
            self.entered.set()
            self.release.wait(2)
        body = b'complete recording' if self.path == '/download' else b'page'
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class IdleTests(unittest.TestCase):
    def start(self, listener=None, usb=False, visit=False):
        if listener is None:
            server = IdleHTTPServer(('127.0.0.1', 0), Request)
        else:
            server = IdleHTTPServer(listener.getsockname(), Request, bind_and_activate=False)
            server.socket.close()
            server.socket = listener.dup()
        server.usb = usb
        server.idle_seconds = .12
        server.visit = visit
        if visit is not None:
            server._visit_active = lambda: server.visit
        worker = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01})
        worker.start()
        self.addCleanup(self.close, server, worker)
        return server, worker

    @staticmethod
    def close(server, worker):
        if worker.is_alive():
            server.shutdown()
            worker.join(2)
        server.server_close()

    def get(self, server, path='/', timeout=2):
        client = http.client.HTTPConnection(*server.socket.getsockname(), timeout=timeout)
        client.request('GET', path)
        response = client.getresponse()
        body = response.read()
        client.close()
        self.assertEqual(response.status, 200)
        return body

    def test_idle_worker_exits_but_manager_listener_accepts_next_visit(self):
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0)); listener.listen()
            server, worker = self.start(listener)
            self.assertEqual(self.get(server), b'page')
            worker.join(1)
            self.assertFalse(worker.is_alive())
            server.server_close()
            with socket.create_connection(listener.getsockname(), timeout=2) as queued:
                queued.sendall(b'GET / HTTP/1.0\r\nHost: localhost\r\n\r\n')
                successor, _ = self.start(listener)
                reply = b''
                while True:
                    data = queued.recv(4096)
                    if not data:
                        break
                    reply += data
                self.assertIn(b'200 OK', reply)
                self.assertTrue(reply.endswith(b'page'))

    def test_slow_download_survives_the_idle_deadline(self):
        Request.entered.clear(); Request.release.clear()
        self.addCleanup(Request.release.set)
        server, worker = self.start()
        result = []
        download = threading.Thread(target=lambda: result.append(self.get(server, '/download')))
        download.start()
        self.assertTrue(Request.entered.wait(1))
        time.sleep(.2)
        self.assertTrue(worker.is_alive())
        Request.release.set(); download.join(2)
        self.assertEqual(result, [b'complete recording'])
        worker.join(1)
        self.assertFalse(worker.is_alive())

    def test_active_visit_keeps_worker_and_usb_listener_does_not_idle(self):
        server, worker = self.start(visit=True)
        time.sleep(.2)
        self.assertTrue(worker.is_alive())
        server.visit = False
        worker.join(1)
        self.assertFalse(worker.is_alive())
        _, usb_worker = self.start(usb=True)
        time.sleep(.2)
        self.assertTrue(usb_worker.is_alive())

    def test_busy_lease_writer_does_not_block_accepts_or_shutdown_the_worker(self):
        with tempfile.TemporaryDirectory() as temp:
            leases = Leases(Path(temp) / 'presence.json', boot=lambda: 'test-boot')
            leases.change('a' * 32, False, True)
            checked = threading.Event()
            with patch('portal_presence.Leases', return_value=leases), held_writer(leases.path):
                server, worker = self.start(visit=None)
                original = server._visit_active
                def visit_active():
                    checked.set()
                    return original()
                server._visit_active = visit_active
                self.assertTrue(checked.wait(1))
                self.assertEqual(self.get(server, timeout=.5), b'page')
                self.assertTrue(worker.is_alive())
            worker.join(1)
            self.assertFalse(worker.is_alive())


if __name__ == '__main__':
    unittest.main()

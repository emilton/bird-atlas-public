"""The login and static-site worker must start without loading recorder APIs."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


class ColdStartTests(unittest.TestCase):
    def run_worker(self, code):
        here = Path(__file__).resolve().parent
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(here), str(here.parent)]))
        return subprocess.run([sys.executable, '-B', '-c', code], env=env, check=True, timeout=15)

    def test_importing_the_web_worker_defers_database_and_status_modules(self):
        code = """
import sys
import server
assert 'station_status' not in sys.modules
assert 'station_activity' not in sys.modules
assert 'sqlite3' not in sys.modules
assert callable(server.StationHandler.serve_page)
"""
        self.run_worker(code)

    def test_first_login_request_serves_static_page_without_verifier_or_recorder_imports(self):
        self.run_worker('''
import http.client
from pathlib import Path
import sys, tempfile, threading
import server, native_web

def unexpected_verifier():
    raise AssertionError('Static login must not initialize a password verifier.')
native_web.verifier = unexpected_verifier

class Handler(server.StationHandler):
    public_web = True
    def log_message(self, *args):
        pass

with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    (root / 'site').mkdir()
    (root / 'site/login.html').write_bytes(b'<html>Bird Atlas login fixture</html>')
    native_web.__file__ = str(root / 'native_web.py')
    with server.ThreadingHTTPServer(('127.0.0.1', 0), Handler) as worker:
        thread = threading.Thread(target=worker.serve_forever, kwargs={'poll_interval': .01})
        thread.start()
        try:
            client = http.client.HTTPConnection(*worker.server_address, timeout=2)
            client.request('GET', '/login?next=%2Fbirds%2F')
            response = client.getresponse()
            assert response.status == 200
            assert response.read() == b'<html>Bird Atlas login fixture</html>'
            assert response.headers['Cache-Control'] == 'no-store'
            client.close()
        finally:
            worker.shutdown()
            thread.join(2)
        assert not thread.is_alive()
assert 'station_status' not in sys.modules
assert 'station_activity' not in sys.modules
assert 'sqlite3' not in sys.modules
''')


if __name__ == '__main__':
    unittest.main()

"""Serve the Pi's own website behind its dedicated HTTPS Funnel.

The listener is loopback-only. Tunnel visitors still sign in; local installer
and USB exemptions never authorize an internet request.
"""
import os
from pathlib import Path
import socket
import sys
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
if not (HERE / 'server.py').is_file():
    sys.path.insert(0, str(HERE / 'atlas-site'))
from server import StationHandler, ThreadingHTTPServer
from native_push import public_origin
import native_web

PORT = 18769


class OnlineHandler(StationHandler):
    public_web = True

    def log_message(self, *args):
        pass  # Never log login bodies, recording URLs or subscription data.

    def local_host(self):
        return self.headers.get('Host') == urlsplit(self.server.public_origin).netloc

    def trusted_settings_link(self):
        return native_web.signed_in(self)

    def requires_settings_password(self):
        return True

    def send_header(self, name, value):
        if name.lower() == 'set-cookie' and 'secure' not in value.lower().split('; '):
            value += '; Secure'
        super().send_header(name, value)

    def do_POST(self):
        # Native APIs validate a local HTTP origin. Normalize only an exact
        # HTTPS same-origin request at this dedicated tunnel listener.
        if not self.local_host() or self.headers.get('Origin') != self.server.public_origin:
            return self.send_error(403)
        self.headers.replace_header('Origin', 'http://' + self.headers['Host'])
        return super().do_POST()

    def serve_page(self, head):
        if not self.local_host():
            return self.send_error(403)
        if native_web.guard(self, head):
            return
        if self.path == '/':
            self.send_response(302)
            self.send_header('Location', '/birds/')
            self.send_header('Content-Length', '0')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            return
        return super().serve_page(head)


def serve():
    origin = public_origin()
    if not origin:
        raise SystemExit('Prepare this station with online_setup.py activate first.')
    if os.getenv('LISTEN_PID') != str(os.getpid()) or os.getenv('LISTEN_FDS') != '1':
        raise SystemExit('Start the online website through bird-atlas-online.socket.')
    with ThreadingHTTPServer(('127.0.0.1', PORT), OnlineHandler, bind_and_activate=False) as server:
        server.socket.close()
        server.socket = socket.socket(fileno=3)
        if server.socket.getsockname() != ('127.0.0.1', PORT):
            raise SystemExit('The online website requires its dedicated loopback socket.')
        server.server_name, server.server_port = 'localhost', PORT
        server.public_origin, server.usb = origin, False
        server.serve_forever()


if __name__ == '__main__':
    serve()

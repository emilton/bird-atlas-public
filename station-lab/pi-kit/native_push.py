"""Bridge the shared notification sender to the native station's authenticated API."""
import http.client
import json
import os
from pathlib import Path
import socket
import sys

ROOT = Path.home() / '.local/share/bird-atlas/push'


def relay(handler, head=False):
    method = handler.command
    if method == 'POST':
        if not handler.local_host() or handler.headers.get('Origin') != 'http://' + handler.headers.get('Host', ''):
            return handler.send_error(403)
        try:
            size = int(handler.headers.get('Content-Length', '0'))
            if handler.headers.get_content_type() != 'application/json' or not 0 < size <= 65536:
                raise ValueError
            body = handler.rfile.read(size)
            if len(body) != size:
                raise ValueError
        except (ValueError, TypeError):
            return handler.send_error(400)
    else:
        body = None
    connection = http.client.HTTPConnection('localhost', timeout=20)
    connection.sock = socket.socket(socket.AF_UNIX)
    connection.sock.settimeout(20)
    try:
        connection.sock.connect(str(ROOT / 'control.sock'))
        headers = {'Content-Type': 'application/json', 'X-Atlas-Native': '1'}
        if getattr(handler, 'trusted_settings_link', lambda: False)():
            headers['X-Atlas-Owner'] = '1'
        if handler.headers.get('X-Bird-Atlas-Password'):
            headers['X-Bird-Atlas-Password'] = handler.headers['X-Bird-Atlas-Password']
        connection.request(method, handler.path, body=body, headers=headers)
        response = connection.getresponse()
        return handler.send(response.status, 'application/json', response.read())
    except (OSError, http.client.HTTPException):
        if method == 'GET' and handler.path == '/api/push/config':
            value = {'stars': None, 'publicKey': '', 'configured': False, 'origin': ''}
            return handler.send(200, 'application/json', json.dumps(value).encode())
        return handler.send(503, 'application/json', b'{"error":"Phone alert service is unavailable. Retry after station setup."}')
    finally:
        connection.close()


def public_origin():
    """Read the station's prepared HTTPS address without starting the sender."""
    config = Path.home() / '.config/bird-atlas/alerts.json'
    origin = json.loads(config.read_text()).get('origin', '') if config.exists() else ''
    # Share the same strict origin validation as the home package.
    from urllib.parse import urlsplit
    url = urlsplit(origin)
    if origin and (url.scheme != 'https' or not url.hostname or url.username or url.password or
                   url.path not in ('', '/') or url.query or url.fragment or any(c.isspace() for c in origin)):
        raise ValueError('Configure an HTTPS origin without credentials, a path, query, or fragment.')
    return origin.rstrip('/')


def serve():
    import runpy
    origin = public_origin()
    os.environ['BIRD_ATLAS_PUSH_NATIVE'] = '1'
    os.environ['BIRD_ATLAS_PUSH_STATE'] = str(ROOT)
    os.environ['BIRD_ATLAS_PUBLIC_ORIGIN'] = origin.rstrip('/') or 'https://atlas.example.invalid'
    runpy.run_path(str(Path(__file__).with_name('push.py')), run_name='__main__')


if __name__ == '__main__':
    serve()

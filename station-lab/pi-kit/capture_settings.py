"""Authenticated native microphone preference, shared by capture and live listening."""
import fcntl
from hashlib import sha256
import json
import os
import re
import tempfile

import auto_capture


def read():
    return {'microphone': auto_capture.selection()}


def revision(value):
    return '"' + sha256(json.dumps(value, sort_keys=True).encode()).hexdigest() + '"'


def get(handler):
    value = read()
    devices = [{'id': c.id, 'name': c.source()['name'], 'detail': c.name, 'connected': True}
               for c in auto_capture.available()]
    return handler.send(200, 'application/json', json.dumps({**value, 'inputs': devices}).encode(), revision(value))


def post(handler):
    from detector_settings import password_authorization
    if not handler.local_host() or handler.headers.get('Origin') != 'http://' + handler.headers.get('Host', ''):
        return handler.send_error(403)
    if not getattr(handler, 'trusted_settings_link', lambda: False)():
        denied = password_authorization(handler.headers, required=True)
        if denied:
            return handler.send(denied[0], 'application/json', json.dumps({'error': denied[1]}).encode())
    try:
        size = int(handler.headers.get('Content-Length', '0'))
        if handler.headers.get_content_type() != 'application/json' or not 0 < size <= 512:
            raise ValueError('Expected a small microphone preference.')
        value = json.loads(handler.rfile.read(size))
        if (not isinstance(value, dict) or set(value) != {'microphone'} or
                not isinstance(value['microphone'], str) or not re.fullmatch(r'automatic|[a-f0-9]{16}', value['microphone'])):
            raise ValueError('Choose a microphone from the list.')
        dest = auto_capture.preference()
        dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with dest.with_suffix('.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if handler.headers.get('If-Match') not in (None, revision(read())):
                return handler.send(412, 'application/json', b'{"error":"Microphone changed in another window. Reload before saving."}')
            if value['microphone'] != 'automatic' and value['microphone'] not in {c.id for c in auto_capture.available()}:
                raise ValueError('That microphone is disconnected. Refresh inputs and choose a connected microphone.')
            with tempfile.NamedTemporaryFile(mode='w', dir=dest.parent, delete=False) as out:
                try:
                    json.dump(value, out); out.write('\n'); out.flush(); os.fsync(out.fileno())
                    os.chmod(out.name, 0o600); os.replace(out.name, dest)
                finally:
                    from pathlib import Path
                    Path(out.name).unlink(missing_ok=True)
        return handler.send(200, 'application/json', json.dumps(value).encode(), revision(value))
    except (OSError, ValueError, TypeError) as error:
        return handler.send(400, 'application/json', json.dumps({'error': str(error)}).encode())

"""Native Pi temperature preferences, independent of detector confidence."""
import fcntl
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import tempfile

import station_mode

DEFAULT = {"enabled": True, "target_c": 65}


class Changed(ValueError):
    pass


def location(home=None):
    root = Path(home) / '.config' if home is not None else Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    return root / 'bird-atlas/thermal.json'


def validate(value):
    if (not isinstance(value, dict) or set(value) != {'enabled', 'target_c'} or type(value['enabled']) is not bool
            or type(value['target_c']) not in (int, float) or not math.isfinite(value['target_c'])
            or not 45 <= value['target_c'] <= 80):
        raise ValueError('Choose a target temperature from 45 to 80 °C.')
    return dict(value)


def read(home=None):
    try:
        return validate(json.loads(location(home).read_text()))
    except FileNotFoundError:
        return dict(DEFAULT)


def embedded(home=None):
    if home is None:
        return station_mode.read()['embedded']
    home = Path(home)
    try:
        return station_mode.validate(json.loads((home / '.config/bird-atlas/station-mode.json').read_text()))['embedded']
    except FileNotFoundError:
        from portal_presence import default_embedded
        return default_embedded((home / '.local/share/bird-atlas-site/current/site/index.html').read_bytes())


def revision(value):
    return '"' + sha256(json.dumps(value, sort_keys=True).encode()).hexdigest() + '"'


def supported():
    try:
        return (b'Raspberry Pi' in Path('/proc/device-tree/model').read_bytes()
                and Path('/opt/bird-atlas-thermal/thermal_control.py').is_file())
    except OSError:
        return False


def runtime_status(user=None):
    if user is None:
        import pwd
        user = pwd.getpwuid(os.getuid()).pw_name
    try:
        return json.loads((Path('/run') / ('bird-atlas-thermal-' + user) / 'status.json').read_text())
    except (OSError, ValueError):
        return {'state': 'Temperature control is starting.'}


def write(value, expected=None):
    value = validate(value)
    if not supported():
        raise RuntimeError('Temperature control is unavailable on this station.')
    dest = location()
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Mode saves and thermal saves serialize their embedded-mode decision.
    with station_mode.location().with_suffix('.lock').open('a') as mode_lock, dest.with_suffix('.lock').open('a') as lock:
        fcntl.flock(mode_lock, fcntl.LOCK_EX)
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not embedded():
            raise RuntimeError('Temperature control can be changed only in Embedded mode.')
        if expected is not None and expected != revision(read()):
            raise Changed('Temperature settings changed in another window. Reload before saving.')
        with tempfile.NamedTemporaryFile(dir=dest.parent, mode='w', delete=False) as out:
            try:
                json.dump(value, out); out.write('\n'); out.flush(); os.fsync(out.fileno())
                os.chmod(out.name, 0o600); os.replace(out.name, dest)
            finally:
                Path(out.name).unlink(missing_ok=True)
    return value


def get(handler):
    value = read()
    payload = {**value, 'supported': supported(), 'embedded': embedded(), 'runtime': runtime_status()}
    return handler.send(200, 'application/json', json.dumps(payload).encode(), revision(value))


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
            raise ValueError('Expected a small temperature-settings request.')
        value = write(json.loads(handler.rfile.read(size)), handler.headers.get('If-Match'))
        return handler.send(200, 'application/json', json.dumps(value).encode(), revision(value))
    except Changed as error:
        code, message = 412, str(error)
    except RuntimeError as error:
        code, message = 409, str(error)
    except (ValueError, TypeError) as error:
        code, message = 400, str(error)
    except OSError:
        code, message = 503, 'Temperature settings are unavailable.'
    return handler.send(code, 'application/json', json.dumps({'error': message}).encode())

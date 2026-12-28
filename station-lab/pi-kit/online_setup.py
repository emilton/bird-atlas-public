"""Prepare a station before handoff; recipients only join Wi-Fi and enroll phones.

Run as the existing station service account. Account enrollment, Funnel policy
and non-expiring device keys are preparation tasks, never recipient settings.
"""
import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request

BASE = Path.home() / '.local/share/bird-atlas-site'
UNITS = Path.home() / '.config/systemd/user'
DAEMON = 'bird-atlas-online-tailscale.service'
SOCKET = 'bird-atlas-online.socket'
SERVICE = 'bird-atlas-online.service'


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def output(*args):
    return subprocess.check_output(args, text=True, timeout=15).strip()


def unit_state(name):
    result = subprocess.run(['systemctl', '--user', 'show', name, '-p', 'UnitFileState,ActiveState'],
                            text=True, capture_output=True, timeout=15)
    return dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)


def socket_path():
    return Path(os.environ.get('XDG_RUNTIME_DIR', '/run/user/' + str(os.getuid()))) / 'bird-atlas-online-tailscale/tailscaled.sock'


def tailscale(*args):
    return ['tailscale', '--socket=' + str(socket_path()), *args]


def daemon_unit():
    executable = shutil.which('tailscaled') or '/usr/sbin/tailscaled'
    if not Path(executable).is_file() or not shutil.which('tailscale'):
        raise RuntimeError('Install the official Tailscale Linux package before preparation.')
    return f'''[Unit]
Description=Bird Atlas independent online connection
After=network-online.target

[Service]
RuntimeDirectory=bird-atlas-online-tailscale
RuntimeDirectoryMode=0700
UMask=0077
ExecStart={executable} --tun=userspace-networking --port=0 --statedir=%h/.local/state/bird-atlas-online-tailscale --socket=%t/bird-atlas-online-tailscale/tailscaled.sock
Restart=on-failure
RestartSec=5
NoNewPrivileges=true

[Install]
WantedBy=default.target
'''


def gateway_units():
    return {SOCKET: '''[Unit]
Description=Bird Atlas online website socket

[Socket]
ListenStream=127.0.0.1:18769
NoDelay=true

[Install]
WantedBy=sockets.target
''', SERVICE: '''[Unit]
Description=Bird Atlas authenticated online website
Requires=bird-atlas-online.socket
After=bird-atlas-online.socket

[Service]
ExecStart=/usr/bin/python3 -B %h/.local/share/bird-atlas-site/current/native_online.py
UMask=0077
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
Nice=10
'''}


def atomic(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


@contextmanager
def release_lock():
    BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (BASE / '.home-release.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def prepare():
    unit = daemon_unit()
    target = UNITS / DAEMON
    if target.exists() and target.read_text() != unit:
        raise RuntimeError('Existing custom online daemon configuration; preparation stopped.')
    with release_lock():
        state = Path.home() / '.local/state/bird-atlas-online-tailscale'
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        atomic(target, unit.encode())
        run('systemctl', '--user', 'daemon-reload')
        run('systemctl', '--user', 'enable', '--now', DAEMON)
    print('Online daemon prepared. Enroll this station using the dedicated socket:')
    print(' '.join(tailscale('up', '--accept-dns=false', '--accept-routes=false',
                            '--hostname=bird-atlas-' + os.uname().nodename,
                            '--advertise-tags=tag:bird-atlas-station')))
    print('The preparation account must allow that tag and Funnel. Disable device-key expiry before activation.')


def identity(status):
    if status.get('BackendState') != 'Running':
        raise RuntimeError('Enroll this station in its preparation account first.')
    node = status.get('Self') or {}
    name = node.get('DNSName', '').rstrip('.')
    if not name.endswith('.ts.net') or '/' in name or ':' in name or any(c.isspace() for c in name):
        raise RuntimeError('The station has no valid stable Tailscale DNS name.')
    if 'tag:bird-atlas-station' not in (node.get('Tags') or []):
        raise RuntimeError('Use the prepared station tag and restricted account policy before handoff.')
    expiry = node.get('KeyExpiry')
    if expiry and not expiry.startswith('0001-01-01'):
        raise RuntimeError('Disable this station device-key expiry before handoff.')
    return 'https://' + name


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def check_gateway(origin):
    client = build_opener(ProxyHandler({}), NoRedirect())
    for path, expected in [('/birds/', 303), ('/api/push/config', 401), ('/login', 200)]:
        request = Request('http://127.0.0.1:18769' + path, headers={'Host': urlsplit(origin).netloc})
        try:
            response = client.open(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            if response.code != expected:
                raise RuntimeError('Online gateway authentication check failed for ' + path)


def activate():
    origin = identity(json.loads(output(*tailscale('status', '--json'))))
    release = (BASE / 'current').resolve()
    if not (release / 'native_online.py').is_file():
        raise RuntimeError('Install the matching Pi website release first.')
    config = Path.home() / '.config/bird-atlas/alerts.json'
    if not (config.parent / 'web-access/check-token').is_file():
        raise RuntimeError('Prepare this station website login before exposing it.')
    old_funnel = json.loads(output(*tailscale('funnel', 'status', '--json')) or '{}')
    web = old_funnel.get('Web') or {}
    expected_host = urlsplit(origin).netloc + ':443'
    if web and (set(web) != {expected_host} or
                web[expected_host].get('Handlers') != {'/': {'Proxy': 'http://127.0.0.1:18769'}}):
        raise RuntimeError('Existing unrelated Funnel configuration; activation stopped.')
    with release_lock():
        directory = BASE / 'backups'
        directory.mkdir(exist_ok=True)
        backup = Path(tempfile.mkdtemp(prefix='online-before-', dir=directory))
        units = gateway_units()
        paths = [config, *(UNITS / name for name in units)]
        previous = {str(p): p.read_text() if p.exists() else None for p in paths}
        states = {name: unit_state(name) for name in units}
        atomic(backup / 'previous.json', (json.dumps({'files': previous, 'units': states,
               'origin': origin, 'release': str(release), 'funnel': old_funnel, 'verified': False}, indent=2) + '\n').encode())
        try:
            settings = json.loads(previous[str(config)] or '{}')
            settings['origin'] = origin
            atomic(config, (json.dumps(settings, indent=2) + '\n').encode())
            for name, body in units.items():
                atomic(UNITS / name, body.encode())
            run('systemctl', '--user', 'daemon-reload')
            run('systemctl', '--user', 'enable', '--now', SOCKET)
            run('systemctl', '--user', 'stop', SERVICE)
            run('systemctl', '--user', 'restart', 'bird-atlas-push.service')
            check_gateway(origin)
            run(*tailscale('funnel', '--bg', '--yes', '--https=443', 'http://127.0.0.1:18769'))
            record = json.loads((backup / 'previous.json').read_text())
            record['gateway_verified'] = True
            # A remote HTTPS/phone check still has to verify the public path.
            atomic(backup / 'previous.json', (json.dumps(record, indent=2) + '\n').encode())
        except BaseException:
            if not web:
                subprocess.run(tailscale('funnel', '--https=443', 'off'), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(['systemctl', '--user', 'stop', SERVICE, SOCKET], check=False)
            for p, value in previous.items():
                if value is None:
                    Path(p).unlink(missing_ok=True)
                else:
                    atomic(Path(p), value.encode())
            run('systemctl', '--user', 'daemon-reload')
            for name, state in states.items():
                if previous[str(UNITS / name)] is None:
                    (UNITS / 'sockets.target.wants' / name).unlink(missing_ok=True)
                    continue
                if state.get('UnitFileState') in ('enabled', 'disabled'):
                    run('systemctl', '--user', 'enable' if state['UnitFileState'] == 'enabled' else 'disable', name)
                if state.get('ActiveState') == 'active':
                    run('systemctl', '--user', 'start', name)
            run('systemctl', '--user', 'restart', 'bird-atlas-push.service')
            raise
    print('Phone enrollment: ' + origin + '/birds/atlas/settings.html#push-settings')
    print('Private rollback metadata: ' + str(backup / 'previous.json'))


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'activate', 'check'))
    args = parser.parse_args()
    if args.action == 'prepare':
        prepare()
    elif args.action == 'activate':
        activate()
    else:
        origin = identity(json.loads(output(*tailscale('status', '--json'))))
        check_gateway(origin)
        print('Station identity, non-expiring key and authenticated local gateway verified: ' + origin)

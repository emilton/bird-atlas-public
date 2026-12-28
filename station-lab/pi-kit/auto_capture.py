"""Use Codec Zero, otherwise a USB microphone, otherwise wait for capture."""
import argparse
from dataclasses import dataclass, asdict
from hashlib import sha256
import json
import os
from pathlib import Path
import pwd
import re
import subprocess
import sys
import tempfile
import time

RUNTIME = Path('/run')


@dataclass(frozen=True)
class Capture:
    card: str
    index: int
    device: int
    name: str
    kind: str
    identity: str
    location: str = ''
    generation: int = 0

    @property
    def id(self):
        return sha256((self.identity + '|' + self.location + '|' + str(self.device)).encode()).hexdigest()[:16]

    def source(self):
        return {'name': 'USB microphone' if self.kind == 'usb' else 'Codec Zero microphone',
                'device': f':{self.index},{self.device}' if self.kind == 'usb' else self.name,
                'samplerate': 48000, 'gain': 0}


def available(listing=None, *, sound=Path('/sys/class/sound'), devices=Path('/dev/snd')):
    if listing is None:
        listing = subprocess.run(['arecord', '-l'], capture_output=True, text=True, timeout=5,
                                 env={**os.environ, 'LC_ALL': 'C'}).stdout
    captures = []
    pattern = r'^card (\d+): (\S+) \[([^\]]+)\], device (\d+): [^\[]+\[([^\]]+)\]'
    for match in re.finditer(pattern, listing, re.M):
        index, card, name, device, pcm = match.groups()
        capture_node = devices / f'pcmC{index}D{device}c'
        if not capture_node.exists():
            continue
        # A reattached input may reuse its name, card number and physical port.
        # Its new devtmpfs inode distinguishes it from the stale open pipeline,
        # while an ordinary udev refresh of the same node keeps capture running.
        generation = capture_node.stat().st_ino
        location = (sound / ('card' + index) / 'device').resolve()
        identity = ''
        for parent in [location, *location.parents]:
            if (parent / 'idVendor').is_file() and (parent / 'idProduct').is_file():
                serial = (parent / 'serial').read_text().strip() if (parent / 'serial').exists() else ''
                identity = 'usb-id:' + ':'.join([(parent / 'idVendor').read_text().strip(),
                                                (parent / 'idProduct').read_text().strip(), serial])
                break
        if identity:
            captures.append(Capture(card, int(index), int(device), name + ', ' + pcm, 'usb', identity, str(parent), generation))
        elif name == 'RPi Codec Zero' and device == '0':
            captures.append(Capture(card, int(index), 0, name, 'codec', 'codec-zero', generation=generation))
    return sorted(captures, key=lambda capture: (capture.kind != 'codec', capture.location, capture.device, capture.name, capture.card))


def preference(home=None):
    root = Path(home) / '.config' if home else Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    return root / 'bird-atlas/microphone.json'


def selection(home=None):
    try:
        return json.loads(preference(home).read_text())['microphone']
    except FileNotFoundError:
        return 'automatic'


def discover(listing=None, *, sound=Path('/sys/class/sound'), devices=Path('/dev/snd'), home=None):
    captures = available(listing, sound=sound, devices=devices)
    selected = selection(home)
    if selected != 'automatic':
        matches = [capture for capture in captures if capture.id == selected]
        if not matches:
            raise ValueError('The selected microphone is disconnected; waiting for it to return')
        return matches[0]
    codec = [capture for capture in captures if capture.kind == 'codec']
    choices = codec or [capture for capture in captures if capture.kind == 'usb']
    if not choices:
        raise ValueError('No supported microphone is present; waiting for recorder')
    # Physical USB port order stays stable when ALSA card numbers change.
    return min(choices, key=lambda capture: (capture.location, capture.device, capture.name, capture.card))


def wait_for_capture(seconds):
    deadline = time.monotonic() + seconds
    while True:
        try:
            return discover()
        except ValueError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(.5)


def configure(kit, config, card_file):
    selected = wait_for_capture(6)
    # Also runs from an isolated /opt adapter on an existing pinned installation.
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(kit), str(here / 'codec-zero'), str(kit / 'codec-zero')]
    import codec_zero
    if selected.kind == 'codec':
        codec_zero.restore(selected.card, 'mic')
    codec_zero.configure(kit, Path.home() / '.local/share/bird-atlas', config,
                         managed=True, source=selected.source())
    card_file.write_text(selected.card + '\n')
    card_file.with_name('selected.json').write_text(json.dumps(asdict(selected)) + '\n')
    print('Selected ' + selected.kind + ' microphone: ' + selected.name, flush=True)


def portal_paused(user, account):
    marker = RUNTIME / ('bird-atlas-portal-priority-' + user) / 'owned.json'
    if marker.exists():
        owned = json.loads(marker.read_text())
        if owned.get('boot') == Path('/proc/sys/kernel/random/boot_id').read_text().strip():
            return True
    sys.path.insert(0, str(Path(account.pw_dir) / 'birdnet-pi-test'))
    from portal_presence import Leases, state_path, live_state_path
    return Leases(state_path(account.pw_uid)).read()['paused'] or Leases(live_state_path(account.pw_uid)).read()['paused']


def already_capturing(selected, user):
    try:
        current = RUNTIME / ('bird-atlas-recorder-' + user) / 'selected.json'
        if json.loads(current.read_text()) != asdict(selected):
            return False
        status = Path('/proc/asound') / selected.card / f'pcm{selected.device}c/sub0/status'
        return 'state: RUNNING' in status.read_text()
    except (OSError, ValueError):
        return False


def defer_capture(user, inactive_at):
    """Hand a one-shot device event to the controller across a portal pause."""
    directory = RUNTIME / ('bird-atlas-portal-priority-' + user)
    directory.mkdir(mode=0o711, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', dir=directory, delete=False) as out:
        try:
            out.write(inactive_at)
            out.flush()
            os.replace(out.name, directory / 'pending-capture')
        finally:
            Path(out.name).unlink(missing_ok=True)


def refresh(user):
    """A capture-device add event may start/reconfigure an enabled station."""
    if os.geteuid() != 0:
        raise ValueError('Hot-plug refresh must run as root through systemd')
    account = pwd.getpwnam(user)
    unit = 'bird-atlas-recorder@' + user + '.service'
    result = subprocess.run(['systemctl', 'show', unit, '-p', 'UnitFileState', '-p', 'ActiveState',
                             '-p', 'Result', '-p', 'InactiveEnterTimestampMonotonic'],
                            capture_output=True, text=True, check=True, timeout=5)
    state = dict(line.split('=', 1) for line in result.stdout.splitlines())
    if state['UnitFileState'] != 'enabled' or state['ActiveState'] in ('activating', 'deactivating'):
        return
    # Only an unmet microphone ExecCondition identifies an inactive recorder
    # waiting for hardware. A successful operator stop must stay stopped.
    waiting = state['ActiveState'] == 'inactive' and state.get('Result') == 'exec-condition'
    if state['ActiveState'] == 'inactive' and not waiting:
        return
    try:
        selected = discover(home=account.pw_dir)
    except ValueError as error:
        print(str(error), flush=True)
        return
    # Preserve an intentional pause while someone is using the station portal.
    if portal_paused(user, account):
        if waiting:
            defer_capture(user, state['InactiveEnterTimestampMonotonic'])
        return
    if state['ActiveState'] == 'active' and already_capturing(selected, user):
        print('Selected microphone is already capturing; no restart needed', flush=True)
        return
    subprocess.run(['systemctl', 'reset-failed', unit], check=True, timeout=5)
    action = 'restart' if state['ActiveState'] == 'active' else 'start'
    subprocess.run(['systemctl', '--no-block', action, unit], check=True, timeout=5)
    print('Microphone attached: requested recorder ' + action, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    check = commands.add_parser('check')
    check.add_argument('--wait', type=float, default=6)
    prepare = commands.add_parser('configure')
    prepare.add_argument('--kit', type=Path, default=Path.home() / 'birdnet-pi-test')
    prepare.add_argument('--config', type=Path, required=True)
    prepare.add_argument('--card-file', type=Path, required=True)
    hotplug = commands.add_parser('refresh')
    hotplug.add_argument('--user', required=True)
    args = parser.parse_args()
    if args.command == 'check':
        print(json.dumps(asdict(wait_for_capture(args.wait))))
    elif args.command == 'configure':
        configure(args.kit, args.config, args.card_file)
    else:
        refresh(args.user)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))

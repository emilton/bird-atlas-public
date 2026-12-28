"""Embedded-only native-recorder CPU quotas with owned-limit rollback.

Uses the cgroup v2 cpu.max interface documented at
https://docs.kernel.org/admin-guide/cgroup-v2.html#cpu-interface-files .
Never changes global CPU frequencies or Raspberry Pi firmware protection.
"""
import argparse
import json
import math
import os
from pathlib import Path
import pwd
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time

import thermal_settings

CGROUP = Path('/sys/fs/cgroup')
SENSOR = Path('/sys/class/thermal/thermal_zone0/temp')
INSTALL = Path('/opt/bird-atlas-thermal')
SYSTEMD = Path('/etc/systemd/system')
UNIT = 'bird-atlas-thermal@.service'
FILES = ('thermal_control.py', 'thermal_settings.py', 'station_mode.py', 'portal_presence.py')
MINIMUM_CPU_PERCENT = 200
GROUP_LOOKUP_SECONDS = 10


def atomic_json(path, value, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as out:
        try:
            json.dump(value, out, allow_nan=False); out.write('\n'); out.flush(); os.fsync(out.fileno())
            os.chmod(out.name, mode); os.replace(out.name, path)
        finally:
            Path(out.name).unlink(missing_ok=True)


def boot_id():
    return Path('/proc/sys/kernel/random/boot_id').read_text().strip()


def parse_limit(value):
    if not re.fullmatch(r'(max|[1-9][0-9]*) [1-9][0-9]*', value):
        raise ValueError('Invalid CPU allowance.')
    quota, period = value.split()
    return quota, int(period)


def next_quota(quota, temp, target, maximum):
    # Capture, API and export work share this cgroup with inference. On the
    # Pi Zero 2 W, a one-core cap delivered only 84.6 kB/s of nominal 96 kB/s
    # audio and failed a 2s API deadline; two cores sustained the 15-minute test.
    # Preserve burst headroom, bounded by available cores and any lower cap
    # imposed by another administrator; never raise that existing allowance.
    minimum = min(MINIMUM_CPU_PERCENT, maximum)
    if temp >= target + 3:
        return max(minimum, quota - 50)
    if temp >= target:
        return max(minimum, quota - 20)
    if temp <= target - 2:
        return min(maximum, quota + 20)
    return quota


class Controller:
    def __init__(self, unit, marker, *, root=CGROUP, boot=boot_id, cores=None):
        self.unit, self.marker, self.root, self.boot = unit, Path(marker), Path(root).resolve(), boot
        self.cores = os.cpu_count() if cores is None else cores
        self.owned = None
        self.blocked = None
        try:
            value = json.loads(self.marker.read_text())
            path = self.valid_path(value['path'])
            parse_limit(value['original']); parse_limit(value['last'])
            if 'pending' in value:
                parse_limit(value['pending'])
            if value['boot'] == self.boot() and type(value['inode']) is int:
                self.owned = value
        except (OSError, ValueError, KeyError, TypeError):
            pass
        if self.owned is None:
            self.marker.unlink(missing_ok=True)

    def valid_path(self, path):
        path = Path(path).resolve()
        if not path.is_relative_to(self.root) or path.name != 'cpu.max' or path.parent.name != self.unit:
            raise ValueError('CPU control must belong to the native recorder.')
        return path

    def save(self):
        atomic_json(self.marker, self.owned)

    def clear(self):
        self.owned = None
        self.marker.unlink(missing_ok=True)

    def release(self):
        if not self.owned:
            return
        owned = self.owned
        path = self.valid_path(owned['path'])
        try:
            current = path.read_text().strip()
            if path.stat().st_ino == owned['inode'] and current in {owned['last'], owned.get('pending'), owned['original']}:
                if current != owned['original']:
                    path.write_text(owned['original'] + '\n')
                    if path.read_text().strip() != owned['original']:
                        raise RuntimeError('The recorder CPU allowance was not restored.')
        except FileNotFoundError:
            pass  # The old recorder cgroup no longer exists.
        self.clear()

    def tick(self, *, embedded, preferences, path, temperature, unavailable=None):
        generation = json.dumps(preferences, sort_keys=True)
        if not embedded or not preferences['enabled']:
            self.release(); self.blocked = None
            return {'state': 'Off in Standard mode' if not embedded else 'Temperature control off', 'limiting': False}
        if unavailable is not None:
            self.release()
            return {**unavailable, 'limiting': False, 'available': False}
        if path is None:
            self.release()
            return {'state': 'Waiting for recognition', 'limiting': False}
        path = self.valid_path(path)
        current = path.read_text().strip()
        quota, period = parse_limit(current)
        if self.owned and (self.owned['path'] != str(path) or path.stat().st_ino != self.owned['inode']):
            self.release()
        if self.owned and current not in {self.owned['last'], self.owned.get('pending')}:
            self.clear(); self.blocked = generation
        if self.blocked == generation:
            return {'state': 'Existing CPU allowance preserved', 'limiting': False}
        self.blocked = None
        if self.owned:
            original = self.owned['original']
            original_quota, original_period = parse_limit(original)
            maximum = self.owned['maximum']
            previous = self.owned['quota']
        else:
            original, original_period, original_quota = current, period, quota
            maximum = (self.cores or 1) * 100
            if quota != 'max':
                maximum = min(maximum, int(quota) * 100 / period)
            previous = maximum
        if not math.isfinite(temperature) or not 0 < temperature < 120:
            self.release()
            raise ValueError('The processor temperature is unavailable.')
        wanted = next_quota(previous, temperature, preferences['target_c'], maximum)
        desired = original if wanted >= maximum else f'{max(1, round(wanted * original_period / 100))} {original_period}'
        if desired != current:
            if self.owned is None:
                self.owned = {'boot': self.boot(), 'path': str(path), 'inode': path.stat().st_ino,
                              'original': original, 'last': current, 'quota': previous, 'maximum': maximum}
            # Journal both sides before applying, so a crash can safely restore
            # a write that reached the kernel before its acknowledgement.
            self.owned['pending'] = desired; self.save()
            path.write_text(desired + '\n')
            if path.read_text().strip() != desired:
                raise RuntimeError('The recorder CPU allowance was not applied.')
            self.owned.update(last=desired, quota=wanted)
            self.owned.pop('pending', None); self.save()
        elif self.owned:
            self.owned['quota'] = wanted
        if desired == original:
            self.clear()
        at_floor = wanted <= min(MINIMUM_CPU_PERCENT, maximum) and temperature >= preferences['target_c']
        state = 'Limiting recognition' if desired != original else 'Monitoring temperature'
        if at_floor:
            state = 'At minimum recognition CPU allowance'
        return {'state': state,
                'limiting': desired != original, 'temperature_c': temperature,
                'target_c': preferences['target_c'], 'cpu_percent_one_core': wanted if desired != original else None,
                'available': True, 'at_capture_floor': at_floor}


def group_target(unit, *, root=CGROUP):
    raw = subprocess.check_output(['systemctl', 'show', unit, '-p', 'ActiveState,ControlGroup'],
                                  text=True, timeout=10)
    state = dict(line.split('=', 1) for line in raw.splitlines() if '=' in line)
    if 'ActiveState' not in state:
        raise ValueError('The recognition service state was not returned.')
    if state['ActiveState'] != 'active':
        return None, None
    relative = state.get('ControlGroup', '')
    root = Path(root).resolve()
    directory = (root / relative.lstrip('/')).resolve()
    if not relative.startswith('/') or not directory.is_relative_to(root) or directory.name != unit:
        return None, {'state': 'Temperature control unavailable: recognition CPU group is missing',
                      'reason': 'cpu_group_missing'}
    path = directory / 'cpu.max'
    if path.is_file():
        return path, None
    # An active recorder without its quota interface is a capability failure,
    # not a recorder that is still starting. Do not silently claim monitoring.
    try:
        controllers = (directory.parent / 'cgroup.controllers').read_text().split()
        enabled = (directory.parent / 'cgroup.subtree_control').read_text().split()
    except OSError:
        controllers = enabled = []
    reason = 'cpu_controller_not_enabled' if 'cpu' in controllers and 'cpu' not in enabled else 'cpu_quota_unavailable'
    return None, {'state': 'Temperature control unavailable: recognition CPU control is not enabled',
                  'reason': reason}


def group_path(unit):
    """Compatibility helper; run() uses the capability-aware target."""
    path, unavailable = group_target(unit)
    if unavailable:
        raise RuntimeError(unavailable['state'])
    return path


class TargetCache:
    """Bound IPC work even while recognition is stopped or control is absent."""
    def __init__(self, unit, *, lookup=group_target, clock=time.monotonic):
        self.unit, self.lookup, self.clock = unit, lookup, clock
        self.path = self.unavailable = None
        self.next_lookup = 0

    def read(self):
        missing_old_group = self.path is not None and not self.path.is_file()
        if self.clock() >= self.next_lookup or missing_old_group:
            try:
                self.path, self.unavailable = self.lookup(self.unit)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                self.path = None
                self.unavailable = {'state': 'Temperature control unavailable: recognition state could not be read',
                                    'reason': 'cpu_group_query_failed', 'error_type': type(error).__name__}
            self.next_lookup = self.clock() + GROUP_LOOKUP_SECONDS
        return self.path, self.unavailable


def cpu_controller_settings(unit):
    """Ask systemd to enable CPU control without replacing an existing weight.

    CPUAccounting alone does not enable the v2 CPU controller. An explicit
    CPUWeight does; 100 is the kernel default when there is no current weight.
    CPUQuota is intentionally absent so an administrator's cap is preserved.
    """
    result = subprocess.run(['systemctl', 'show', unit, '-p', 'LoadState,CPUWeight'],
                            capture_output=True, text=True, timeout=15)
    values = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
    if values.get('LoadState') not in ('loaded', 'not-found') or (result.returncode and values.get('LoadState') != 'not-found'):
        raise RuntimeError('Could not read the recorder CPU allowance before installation.')
    value = values.get('CPUWeight', '')
    if value in ('', '[not set]', 'infinity', '18446744073709551615'):
        weight = '100'
    elif value in ('0', 'idle'):
        weight = 'idle'
    elif value.isdecimal() and 1 <= int(value) <= 10000:
        weight = str(int(value))
    else:
        raise ValueError('The existing recorder CPU weight is not recognized.')
    return '[Service]\nCPUAccounting=yes\nCPUWeight=' + weight + '\n'


def run(user, cleanup=False):
    account = pwd.getpwnam(user)
    runtime = Path('/run') / ('bird-atlas-thermal-' + user)
    unit = 'bird-atlas-recorder@' + user + '.service'
    controller = Controller(unit, runtime / 'owned.json')
    if cleanup:
        controller.release()
        return
    stopped = threading.Event()
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: stopped.set())
    target, last_status = TargetCache(unit), None
    try:
        while not stopped.is_set():
            try:
                embedded = thermal_settings.embedded(account.pw_dir)
                preferences = thermal_settings.read(account.pw_dir)
                if embedded and preferences['enabled']:
                    cached_path, unavailable = target.read()
                    temperature = int(SENSOR.read_text()) / 1000
                else:
                    cached_path = unavailable = None
                    temperature = 0
                status = controller.tick(embedded=embedded, preferences=preferences, path=cached_path,
                                         temperature=temperature, unavailable=unavailable)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                controller.release()
                status = {'state': 'Temperature control unavailable', 'limiting': False,
                          'available': False, 'error_type': type(error).__name__}
            if status != last_status:
                atomic_json(runtime / 'status.json', status, 0o644)
                last_status = status
            stopped.wait(2)
    finally:
        controller.release()
        atomic_json(runtime / 'status.json', {'state': 'Temperature control stopped', 'limiting': False}, 0o644)


def install(source, backup, user):
    if os.geteuid() != 0:
        raise ValueError('Temperature-control installation requires root.')
    pwd.getpwnam(user)
    source, backup = Path(source).resolve(), Path(backup).resolve()
    backup.mkdir(mode=0o700, parents=True, exist_ok=False)
    service = 'bird-atlas-thermal@' + user + '.service'
    recorder = 'bird-atlas-recorder@' + user + '.service'
    controller_settings = cpu_controller_settings(recorder)
    accounting = SYSTEMD / ('bird-atlas-recorder@' + user + '.service.d') / '85-thermal-accounting.conf'
    targets = {INSTALL / name: source / name for name in FILES}
    targets[SYSTEMD / UNIT] = source / UNIT
    previous = {'user': user, 'files': {}, 'enabled': subprocess.run(['systemctl', 'is-enabled', '--quiet', service], timeout=4).returncode == 0,
                'active': subprocess.run(['systemctl', 'is-active', '--quiet', service], timeout=4).returncode == 0}
    for index, dest in enumerate([*targets, accounting]):
        saved = str(index) if dest.is_file() else None
        if saved:
            shutil.copy2(dest, backup / saved)
        previous['files'][str(dest)] = saved
    atomic_json(backup / 'previous.json', previous)
    try:
        subprocess.run(['systemctl', 'stop', service], check=False, timeout=20)
        for dest, src in targets.items():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest); dest.chmod(0o644)
        accounting.parent.mkdir(parents=True, exist_ok=True)
        accounting.write_text(controller_settings)
        subprocess.run(['systemctl', 'daemon-reload'], check=True, timeout=60)
        subprocess.run(['systemctl', 'enable', '--now', service], check=True, timeout=60)
    except BaseException:
        restore(backup)
        raise


def restore(backup):
    if os.geteuid() != 0:
        raise ValueError('Temperature-control rollback requires root.')
    backup = Path(backup)
    previous = json.loads((backup / 'previous.json').read_text())
    service = 'bird-atlas-thermal@' + previous['user'] + '.service'
    subprocess.run(['systemctl', 'stop', service], check=False, timeout=20)
    subprocess.run(['systemctl', 'disable', service], check=False, timeout=60)
    for name, saved in previous['files'].items():
        dest = Path(name)
        if saved is None:
            dest.unlink(missing_ok=True)
        else:
            shutil.copy2(backup / saved, dest)
    subprocess.run(['systemctl', 'daemon-reload'], check=True, timeout=60)
    if previous['enabled']:
        subprocess.run(['systemctl', 'enable', service], check=True, timeout=60)
    if previous['active']:
        subprocess.run(['systemctl', 'start', service], check=True, timeout=60)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    for command in ('run', 'cleanup'):
        sub.add_parser(command).add_argument('--user', required=True)
    command = sub.add_parser('install')
    command.add_argument('--user', required=True); command.add_argument('--source', type=Path, required=True); command.add_argument('--backup', type=Path, required=True)
    sub.add_parser('restore').add_argument('--backup', type=Path, required=True)
    args = parser.parse_args()
    if args.action in ('run', 'cleanup'):
        run(args.user, args.action == 'cleanup')
    elif args.action == 'install':
        install(args.source, args.backup, args.user)
    else:
        restore(args.backup)

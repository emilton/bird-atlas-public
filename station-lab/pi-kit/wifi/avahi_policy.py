"""Publish station webpage names on network links, excluding maintenance USB."""
from pathlib import Path
import re
import stat
import subprocess

from station_name import atomic

CONFIG = Path('/etc/avahi/avahi-daemon.conf')


def deny_usb(source):
    """Add usb0 to Avahi's server exclusions without restricting other links."""
    lines = source.splitlines(keepends=True)
    section, servers, denials = '', [], []
    for index, line in enumerate(lines):
        value = line.strip()
        if not value or value.startswith(('#', ';')):
            continue
        match = re.fullmatch(r'\[([^]]+)\]\s*', value)
        if match:
            section = match.group(1).casefold()
            if section == 'server':
                servers.append(index)
        elif section == 'server' and re.match(r'deny-interfaces\s*=', value, re.I):
            denials.append(index)
    if len(servers) > 1 or len(denials) > 1:
        raise ValueError('Ambiguous Avahi interface policy requires review')
    if denials:
        index = denials[0]
        values = [item.strip() for item in lines[index].split('=', 1)[1].strip().split(',')
                  if item.strip()]
        if 'usb0' in values:
            return source
        values.append('usb0')
        lines[index] = 'deny-interfaces=' + ','.join(dict.fromkeys(values)) + '\n'
    elif servers:
        index = servers[0] + 1
        if not lines[servers[0]].endswith('\n'):
            lines[servers[0]] += '\n'
        lines[index:index] = [
            '# Bird Atlas USB is SSH maintenance; publish the webpage name on other links.\n',
            'deny-interfaces=usb0\n']
    else:
        if lines and not lines[-1].endswith('\n'):
            lines[-1] += '\n'
        lines += ['\n[server]\n', 'deny-interfaces=usb0\n']
    return ''.join(lines)


def restart_avahi():
    # A factory/early-boot install must not start the network daemon prematurely.
    subprocess.run(['systemctl', 'try-restart', 'avahi-daemon.service'],
                   check=True, timeout=20)


def configure(path=CONFIG, *, restart=restart_avahi):
    """Atomically update the policy; restore its prior text if reload fails."""
    if path.is_symlink() or not path.is_file():
        raise ValueError('Avahi configuration must be a regular file')
    original = path.read_bytes().decode()
    updated = deny_usb(original)
    if updated == original:
        return False
    mode = stat.S_IMODE(path.stat().st_mode)
    atomic(path, updated, mode)
    try:
        restart()
    except Exception as failure:
        atomic(path, original, mode)
        try:
            restart()
        except Exception as restore_failure:
            failure.add_note('Restored Avahi configuration, but retrying the daemon failed: '
                             + str(restore_failure))
        raise
    return True


if __name__ == '__main__':
    configure()

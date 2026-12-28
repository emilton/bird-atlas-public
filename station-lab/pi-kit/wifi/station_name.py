"""Validate and persist the station's local network name without changing Wi-Fi."""
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import tempfile


def validate(value):
    if not isinstance(value, str):
        raise ValueError("Enter a station name.")
    name = value.strip().lower().removesuffix('.local')
    if (not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', name)
            or name in {'localhost', 'localhost6', 'local', 'ip6-localhost'}):
        raise ValueError("Use 1–63 letters, numbers or hyphens; start and end with a letter or number.")
    return name


def hosts_text(text, old, new):
    lines, found = [], False
    for line in text.splitlines():
        body, mark, comment = line.partition('#')
        parts = body.split()
        if parts and parts[0] == '127.0.1.1':
            aliases = [x for x in parts[1:] if x not in {old, old + '.local', new, new + '.local'}]
            line = '127.0.1.1\t' + '\t'.join([new, *aliases])
            if mark:
                line += '\t#' + comment
            found = True
        lines.append(line)
    if not found:
        lines.append('127.0.1.1\t' + new)
    return '\n'.join(lines) + '\n'


def atomic(path, text, mode):
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            os.chmod(temp, mode)
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def rename(value, *, hosts=Path('/etc/hosts')):
    name = validate(value)
    old = socket.gethostname().removesuffix('.local')
    if name == old:
        return name
    original = hosts.read_text()
    mode = stat.S_IMODE(hosts.stat().st_mode)
    atomic(hosts, hosts_text(original, old, name), mode)
    try:
        subprocess.run(['hostnamectl', 'set-hostname', name], check=True, timeout=8)
    except (OSError, subprocess.SubprocessError):
        atomic(hosts, original, mode)
        subprocess.run(['hostnamectl', 'set-hostname', old], check=False, timeout=8)
        raise
    return name

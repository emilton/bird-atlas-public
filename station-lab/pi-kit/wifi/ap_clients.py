"""Count actual associated setup clients; any unknown result inhibits retry.

No address or raw command output is returned or logged. This optional probe does
not install a dependency and never substitutes DHCP leases for associations.
"""
import re
import subprocess


HEADER = re.compile(r"Station (?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2} \(on wlan0\)")


def parse_info(text):
    if len(text) > 65536:
        return False
    interfaces = [line.strip() for line in text.splitlines() if line.strip().startswith('Interface ')]
    modes = [line.strip() for line in text.splitlines() if line.strip().startswith('type ')]
    return interfaces == ['Interface wlan0'] and modes == ['type AP']


def parse_stations(text):
    if len(text) > 262144:
        return None
    count = 0
    for line in text.splitlines():
        if not line.strip():
            continue
        if HEADER.fullmatch(line):
            count += 1
        elif not line[:1].isspace() or count == 0:
            return None
    return count


def associated():
    try:
        info = subprocess.run(['/usr/sbin/iw', 'dev', 'wlan0', 'info'],
                              check=True, capture_output=True, text=True, timeout=.5)
        if not parse_info(info.stdout):
            return None
        stations = subprocess.run(['/usr/sbin/iw', 'dev', 'wlan0', 'station', 'dump'],
                                  check=True, capture_output=True, text=True, timeout=.5)
        return parse_stations(stations.stdout)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None

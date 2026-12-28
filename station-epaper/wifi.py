"""Local radio status for the Raspberry Pi listening screen."""
from contextlib import contextmanager
from dataclasses import dataclass, field
import re
import shutil
import socket
import subprocess
from threading import Event, Thread
from time import monotonic
from typing import Optional


IW = shutil.which("iw") or "/usr/sbin/iw"
NMCLI = shutil.which("nmcli") or "/usr/bin/nmcli"


def station_address():
    return socket.gethostname().split('.', 1)[0] + '.local'


@dataclass(frozen=True)
class WifiStatus:
    mode: str = "unknown"
    ssid: str = ""
    dbm: Optional[float] = None
    address: str = field(default_factory=station_address)

    @property
    def label(self):
        if self.mode in ("client", "hotspot"):
            return self.address
        return {"offline": "No WiFi", "checking": "WiFi...",
                "connecting": "WiFi..."}.get(self.mode, "Wi-Fi ?")

    @property
    def bars(self):
        if self.mode == "hotspot":
            return 4
        if self.dbm is None:
            return 0
        return 1 + sum(self.dbm >= threshold for threshold in (-80, -70, -60))


def iw(*args):
    try:
        result = subprocess.run([IW, *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=1, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    # Some drivers report the association even when signal statistics are unavailable.
    return result.stdout if result.returncode == 0 or result.stdout else None


def networkmanager_state(interface):
    """Read the active profile's mode; Pi firmware can report a hosted AP as managed."""
    try:
        result = subprocess.run([NMCLI, '-g', 'GENERAL.STATE,GENERAL.CON-UUID', 'device', 'show', interface],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=1, check=False)
        match = re.match(rb'(\d+)\b', result.stdout) if result.returncode == 0 else None
        if not match:
            return None, ''
        state = int(match[1])
        lines = result.stdout.splitlines()
        if state == 100 and len(lines) == 2 and re.fullmatch(rb'[0-9a-fA-F-]{36}', lines[1]):
            profile = subprocess.run([NMCLI, '-g', '802-11-wireless.mode', 'connection', 'show',
                                      'uuid', lines[1]], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     timeout=1, check=False)
            if profile.returncode == 0 and profile.stdout.strip() == b'ap':
                return state, 'ap'
        return state, ''
    except (OSError, subprocess.TimeoutExpired):
        return None, ''


def read_wifi():
    inventory = iw("dev")
    if inventory is None:
        return WifiStatus()
    # Separate named interfaces from virtual P2P devices, which can share a radio.
    clients = []
    for block in re.split(rb"(?m)^[ \t]*(?=Interface |Unnamed/non-netdev interface|phy#)", inventory):
        header, _, details = block.partition(b"\n")
        if not header.startswith(b"Interface "):
            continue
        mode = re.search(rb"(?m)^[ \t]*type ([^\n]+)$", details)
        ssid = re.search(rb"(?m)^[ \t]*ssid (.+)$", details)
        if mode and mode[1] == b"AP" and ssid:
            return WifiStatus("hotspot")
        if mode and mode[1] in (b"managed", b"AP"):
            clients.append((header[len(b"Interface "):], ssid[1] if ssid else b""))

    # Empty inventory is common while the radio is starting, not evidence of a
    # disconnected link. Only an explicit "Not connected" result can say that.
    fallback = WifiStatus()
    for interface, configured_ssid in clients:
        link = iw("dev", interface, "link")
        if link is None or not link.startswith(b"Connected to "):
            state, profile_mode = networkmanager_state(interface)
            if state == 100 and profile_mode == 'ap':
                return WifiStatus('hotspot')
            if state is not None and 40 <= state <= 100:
                return WifiStatus('connecting')
            # Without NetworkManager, this may be an unrecognised hosted
            # AP rather than a disconnected client. Do not show a false X.
            fallback = WifiStatus('offline' if link is not None and
                                  link.strip() == b'Not connected.' and state is not None else 'unknown')
            continue
        ssid = re.search(rb"(?m)^[ \t]*SSID: (.+)$", link)
        raw = ssid[1] if ssid else configured_ssid
        raw = re.sub(rb"\\x([0-9a-fA-F]{2})", lambda m: bytes([int(m[1], 16)]), raw)
        name = "".join(ch if ch.isprintable() else "?" for ch in raw.decode("utf-8", errors="replace"))
        signal = re.search(rb"(?m)^[ \t]*signal: (-?\d+(?:\.\d+)?) dBm", link)
        return WifiStatus("client", name, float(signal[1]) if signal else None)
    return fallback


@contextmanager
def watch_wifi():
    """Refresh on demand while a listening or waiting footer is visible."""
    status = WifiStatus('checking')
    stop = Event()
    requested = Event()
    next_sample = monotonic() + 5

    def sample():
        nonlocal status
        while True:
            requested.wait()
            requested.clear()
            if stop.is_set():
                return
            status = read_wifi()

    def current():
        nonlocal next_sample
        now = monotonic()
        if now >= next_sample:
            next_sample = now + 5
            requested.set()
        return status

    worker = Thread(target=sample, name="display-wifi", daemon=True)
    worker.start()
    # Use the boot animation to fetch radio status and the station address before
    # the first status footer is visible.
    requested.set()
    try:
        yield current
    finally:
        stop.set()
        requested.set()
        worker.join()

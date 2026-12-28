"""Coordinate setup over a private local socket; the web process never runs as root."""
import grp
import hmac
import json
import os
from pathlib import Path
import pwd
import select
import socket
import subprocess
import sys
import time

import dbus
from network import AP_ID, AP_IP, Radio, credentials
from recovery import Recovery, HomeRetry

RUN = Path("/run/bird-atlas-wifi")
STATE = RUN / "status.json"
SOCKET = RUN / "control"
PRIVATE = Path("/var/lib/bird-atlas-wifi/device.json")


def serve(user):
    keys = json.loads(PRIVATE.read_text())
    radio = Radio()
    ap = radio.setup_profile(keys["password"])
    networks = radio.nearby(scan=True)
    if not networks and STATE.is_file():
        # The single radio may have no scan results while it is hosting phones.
        try:
            networks = json.loads(STATE.read_text()).get("networks", [])
        except (OSError, ValueError):
            pass
    has_home = bool(radio.homes())
    recovery = Recovery(time.monotonic(), has_home)
    home_retry = HomeRetry()
    retry_attempt = 0
    lease_server = None
    pending = None
    message = ""
    next_scan = 0
    last = {}
    failed_codes = []

    def status(mode, address):
        nonlocal last
        data = {"mode": mode, "address": address, "message": message, "networks": networks}
        if data != last:
            tmp = STATE.with_suffix(".tmp")
            tmp.write_text(json.dumps(data))
            tmp.chmod(0o644)
            tmp.replace(STATE)
            last = data

    def stop_dhcp():
        nonlocal lease_server
        if lease_server is not None:
            lease_server.terminate()
            lease_server.wait(timeout=5)
            lease_server = None

    def start_dhcp():
        nonlocal lease_server
        if radio.shared_setup_active is True:
            # NetworkManager already serves DHCP for a legacy shared profile.
            # Do not compete for its sockets or stop its process.
            stop_dhcp()
            return
        if lease_server and lease_server.poll() is None:
            return
        lease_server = subprocess.Popen([
            "/usr/sbin/dnsmasq", "--keep-in-foreground", "--conf-file=/dev/null", "--interface=wlan0",
            "--bind-interfaces", "--except-interface=lo", "--listen-address="+AP_IP, "--no-resolv",
            "--no-hosts", "--address=/#/"+AP_IP, "--local=/#/", "--dhcp-authoritative",
            "--dhcp-range=192.168.4.20,192.168.4.150,255.255.255.0,1h",
            "--dhcp-option=option:router,"+AP_IP, "--dhcp-option=option:dns-server,"+AP_IP,
            "--dhcp-leasefile=/var/lib/bird-atlas-wifi/dhcp.leases", "--pid-file=",
        ])

    SOCKET.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(str(SOCKET))
        os.chown(SOCKET, 0, grp.getgrnam(user).gr_gid)
        SOCKET.chmod(0o660)
        listener.listen(4)
        try:
            while True:
                now = time.monotonic()
                if pending and now >= pending[0]:
                    _, ssid, password, hidden = pending
                    pending = None
                    stop_dhcp()
                    status("joining", "")
                    try:
                        joined = radio.join(ssid, password, hidden)
                    except dbus.DBusException:
                        joined = False
                    del password
                    message = "" if joined else "Couldn’t join that network. Check the name and password, then try again."
                    if not joined:
                        radio.activate(ap, 20)
                    has_home = bool(radio.homes())
                    home_retry.attempted(time.monotonic())
                    recovery.defer(time.monotonic())
                active, address = radio.active()
                mode = "hotspot" if active == AP_ID and address == AP_IP else "home" if active and address else "waiting"
                action = recovery.action(time.monotonic(), mode, pending=pending is not None)
                if action == "hotspot":
                    try:
                        radio.activate(ap, 20)
                    except dbus.DBusException:
                        pass
                    continue
                if active == AP_ID and address == AP_IP:
                    mode = "hotspot"
                    start_dhcp()
                elif active and address:
                    mode = "home"
                    retry_attempt = 0
                    stop_dhcp()
                    if now >= next_scan:
                        networks = radio.nearby()
                        next_scan = now + 30
                else:
                    mode = "waiting"
                    stop_dhcp()
                    cached = radio.nearby()
                    if cached:
                        networks = cached
                can_probe = mode == 'hotspot' and has_home and pending is None
                queue_busy = bool(select.select([listener], [], [], 0)[0]) if can_probe else False
                clients = radio.setup_clients() if can_probe and not queue_busy else None
                if home_retry.ready(time.monotonic(), mode, has_home=has_home,
                                    clients=clients, pending=pending is not None or queue_busy):
                    # Serve a queued setup operation first. Recheck actual AP
                    # associations immediately before taking down this radio.
                    queued = bool(select.select([listener], [], [], 0)[0])
                    if queued:
                        home_retry.ready(time.monotonic(), mode, has_home=has_home,
                                         clients=None, pending=True)
                    else:
                        stop_dhcp()
                        # Both DHCP termination and the optional iw probe can
                        # take time. A final queue check must follow both.
                        confirmed = radio.setup_clients()
                        queued = bool(select.select([listener], [], [], 0)[0])
                        if queued or type(confirmed) is not int or confirmed != 0:
                            current, current_address = radio.active()
                            if current == AP_ID and current_address == AP_IP:
                                start_dhcp()
                            home_retry.ready(time.monotonic(), mode, has_home=has_home,
                                             clients=None, pending=True)
                            continue
                        joined = False
                        status('joining', '')
                        try:
                            joined = radio.reconnect(retry_attempt, 42)
                        except dbus.DBusException:
                            pass
                        finally:
                            retry_attempt += 1
                            home_retry.attempted(time.monotonic())
                        restored = False
                        if not joined:
                            try:
                                restored = radio.activate(ap, 20)
                            except dbus.DBusException:
                                pass  # Normal fallback continues to restore AP.
                        message = ('' if joined else
                                   'Home Wi-Fi is unavailable. Setup Wi-Fi is available between retries.' if restored else
                                   'Home Wi-Fi is unavailable. Restoring setup Wi-Fi.')
                        recovery.defer(time.monotonic())
                        continue
                try:
                    radio.publish(address)
                except dbus.DBusException:
                    radio.published = None  # Retry after avahi or the link restarts.
                status("joining" if pending else mode, address)
                timeout = max(0.0, min(3.0, pending[0]-now)) if pending else 3.0
                if not select.select([listener], [], [], timeout)[0]:
                    continue
                conn, _ = listener.accept()
                with conn:
                    conn.settimeout(25)
                    try:
                        raw = conn.makefile("rb").readline(4097)
                        if len(raw) > 4096:
                            raise ValueError("Request too large.")
                        req = json.loads(raw)
                        trusted_link = req.get("local") is True or (mode == "hotspot" and req.get("setup") is True)
                        if not trusted_link:
                            failed_codes = [t for t in failed_codes if now-t < 300]
                            if len(failed_codes) >= 8:
                                raise ValueError("Wait five minutes before trying another setup code.")
                            owner = req.get("owner", "")
                            if not isinstance(owner, str) or not hmac.compare_digest(owner.encode(), keys["owner"].encode()):
                                failed_codes.append(now)
                                raise ValueError("Enter the device setup code printed on the label.")
                        if req.get("op") == "authorize":
                            response = {"ok": True}
                        elif req.get("op") == "rename":
                            name = radio.rename(req.get("name"))
                            from provision import label
                            label()
                            account = pwd.getpwnam(user)
                            target = Path(account.pw_dir) / '.local/share/bird-atlas-setup/setup.png'
                            if target.parent.is_dir():
                                # Write the user's label with that user's permissions.
                                # A user-controlled destination must not be followed by root.
                                writer = ("import os,sys; f=os.open(sys.argv[1],os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o600); "
                                          "os.write(f,sys.stdin.buffer.read()); os.close(f)")
                                subprocess.run(['/usr/sbin/runuser', '-u', user, '--', sys.executable,
                                                '-c', writer, str(target)],
                                               input=PRIVATE.with_name('setup.png').read_bytes(), check=True, timeout=10)
                            response = {"ok": True, "name": name, "url": "http://" + name + ".local",
                                        "message": "Station name saved."}
                        elif req.get("op") == "join":
                            if pending:
                                raise ValueError("A network change is already in progress.")
                            credentials(req.get("ssid"), req.get("password"))
                            pending = (time.monotonic()+4, req["ssid"], req["password"], req.get("hidden") is True)
                            name = socket.gethostname().removesuffix('.local')
                            message = "Joining home Wi-Fi. Reconnect your phone to that network and open http://" + name + ".local/."
                            status("joining", address)
                            response = {"ok": True, "message": message}
                        else:
                            raise ValueError("Unknown request.")
                        del req, raw
                    except (ValueError, TypeError, OSError, AttributeError, subprocess.SubprocessError, dbus.DBusException) as err:
                        response = {"error": str(err) if isinstance(err, ValueError) else "Invalid request."}
                    try:
                        conn.sendall(json.dumps(response).encode()+b"\n")
                    except OSError:
                        pass
        finally:
            stop_dhcp()


if __name__ == "__main__":
    serve(sys.argv[1])

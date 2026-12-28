"""Install the public access boundary, preserving all existing dashboard and backup routes."""
import argparse
from getpass import getpass, GetPassWarning
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import warnings
from access import USERNAME, VIEW_ONLY, decode_verifier

HERE = Path(__file__).resolve().parent
HOME = Path.home()
ROOT = HOME / ".local/share/bird-atlas-access"
CONFIG = HOME / ".config/bird-atlas-access"
NGINX = HOME / ".config/bird-activity-demo/nginx.conf"
UNIT = HOME / ".config/systemd/user/bird-atlas-access.service"


def run(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout.strip()


def atomic(path, data, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            temp.chmod(mode)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def status(url, headers=None):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=5) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


def viewing_verifier(station, current, *, separate=False):
    """A normal reinstall must never silently replace a separate viewing password."""
    if station.startswith(VIEW_ONLY):
        raise ValueError("Expected the station settings verifier.")
    salt, expected = decode_verifier(station)
    if not separate:
        if current.startswith(VIEW_ONLY):
            decode_verifier(current)
            return current
        return station

    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        password = getpass("New online viewing password: ").encode()
        confirmation = getpass("Repeat the viewing password: ").encode()
    if not 1 <= len(password) <= 256 or not hmac.compare_digest(password, confirmation):
        raise SystemExit("Enter matching passwords of 1 to 256 bytes.")
    if hmac.compare_digest(expected, hashlib.scrypt(password, salt=salt, n=16384, r=8, p=1, dklen=32)):
        raise SystemExit("Choose a viewing password different from the station password.")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password, salt=salt, n=16384, r=8, p=1, dklen=32)
    return VIEW_ONLY + (salt.hex() + ":" + digest.hex()).encode()


def public_origin():
    """Retain the configured sign-in origin when rotating a password."""
    origin = os.environ.get("BIRD_ATLAS_PUBLIC_ORIGIN")
    if not origin and UNIT.is_file():
        saved = re.search(r"^Environment=BIRD_ATLAS_PUBLIC_ORIGIN=(.+)$", UNIT.read_text(), re.M)
        origin = saved[1] if saved else None
    if not origin or not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?", origin):
        raise SystemExit("Set BIRD_ATLAS_PUBLIC_ORIGIN to the public HTTPS origin without a trailing slash.")
    return origin


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--set-viewing-password", action="store_true",
                      help="prompt privately for a separate online viewing password")
    mode.add_argument("--check", action="store_true",
                      help="check the viewing verifier without changing any files")
    args = parser.parse_args(argv)
    os.umask(0o077)
    before = NGINX.read_bytes()
    marker = ("        include " + str(NGINX.with_name("live-locations.conf")) + ";").encode()
    if before.count(marker) != 1:
        raise SystemExit("Unexpected public gateway layout; nothing changed.")
    station = subprocess.check_output(["docker", "exec", "bird-atlas-station-atlas-1", "cat", "/profile/bird-atlas/settings-password.scrypt"]).strip()
    saved = CONFIG / "password.scrypt"
    current = saved.read_bytes().strip() if saved.exists() else b""
    try:
        verifier = viewing_verifier(station, current, separate=args.set_viewing_password)
    except (GetPassWarning, EOFError):
        raise SystemExit("Use a private interactive terminal. No changes made.") from None
    except ValueError:
        raise SystemExit("Check the saved verifiers. No changes made.") from None
    label = "Separate online viewing password" if verifier.startswith(VIEW_ONLY) else "Station password"
    if args.check:
        if not hmac.compare_digest(current, verifier):
            raise SystemExit("Online viewing is out of sync. Rerun install_access.py.")
        print(label + " verifier checked.")
        return
    origin = public_origin()
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    backup = ROOT / ("before-" + stamp)
    backup.mkdir(parents=True, mode=0o700)
    atomic(backup / "public-nginx.conf", before)
    atomic(backup / "unit-before", UNIT.read_bytes() if UNIT.exists() else b"")
    for name in ("password.scrypt", "check-token"):
        path = CONFIG / name
        if path.exists():
            atomic(backup / name, path.read_bytes())
    CONFIG.mkdir(parents=True, exist_ok=True, mode=0o700)
    CONFIG.chmod(0o700)
    if not (CONFIG / "check-token").exists():
        atomic(CONFIG / "check-token", secrets.token_urlsafe(48).encode())
    fingerprint = hashlib.sha256((HERE / "access.py").read_bytes() + (HERE / "gateway.conf").read_bytes()).hexdigest()[:16]
    release = ROOT / ("release-" + fingerprint)
    release.mkdir(exist_ok=True)
    for name in ("access.py", "gateway.conf"):
        atomic(release / name, (HERE / name).read_bytes())
    previous = ROOT / "current"
    old_target = os.readlink(previous) if previous.is_symlink() else None
    temp_link = ROOT / ".next"
    temp_link.unlink(missing_ok=True)
    temp_link.symlink_to(release.name)
    temp_link.replace(previous)
    unit = ("[Unit]\nDescription=Bird Atlas public password verification\n"
            "[Service]\nExecStart=/usr/bin/python3 %h/.local/share/bird-atlas-access/current/access.py\n"
            f"Environment=BIRD_ATLAS_PUBLIC_ORIGIN={origin}\n"
            "Environment=PYTHONDONTWRITEBYTECODE=1\nUMask=0077\nNoNewPrivileges=true\n"
            "RestrictSUIDSGID=true\nLockPersonality=true\nMemoryMax=96M\nTasksMax=48\nCPUQuota=50%\n"
            "Restart=on-failure\nRestartSec=3\n[Install]\nWantedBy=default.target\n")
    atomic(UNIT, unit.encode())
    include = ("        include " + str(ROOT / "current/gateway.conf") + ";\n").encode()
    desired = before if include in before else before.replace(marker, include + marker)
    anchor = b'        "POST:/live/settings-save" 1;'
    additions = b"".join(b'        "POST:/live/auth/' + name + b'" 1;\n' for name in (b"login", b"logout")
                         if b'"POST:/live/auth/' + name + b'"' not in desired)
    if additions:
        if desired.count(anchor) != 1:
            raise SystemExit("Unexpected public method allowlist.")
        desired = desired.replace(anchor, additions + anchor)
    try:
        atomic(saved, verifier)
        run("systemctl", "--user", "daemon-reload")
        run("systemctl", "--user", "enable", "--now", "bird-atlas-access.service")
        run("systemctl", "--user", "restart", "bird-atlas-access.service")
        import base64
        credential = "Basic " + base64.b64encode(b"__check__:" + (CONFIG / "check-token").read_bytes().strip()).decode()
        for attempt in range(20):
            try:
                if status("http://127.0.0.1:8799/check", {"Authorization": credential}) == 204:
                    break
            except OSError:
                pass
            time.sleep(.2)
        else:
            raise RuntimeError("The password verifier did not start.")
        atomic(NGINX, desired)
        run("/usr/sbin/nginx", "-t", "-c", str(NGINX))
        run("systemctl", "--user", "kill", "--kill-whom=main", "--signal=HUP", "bird-activity-demo.service")
        time.sleep(.3)
        for path in ["/live/", "/live/api/status", "/live/api/microphones/settings"]:
            if status("http://127.0.0.1:8798" + path) != 401:
                raise RuntimeError("An anonymous public route was not protected: " + path)
        if status("http://127.0.0.1:8798/live/api/status", {"Authorization": credential}) != 200:
            raise RuntimeError("Authenticated public data was unavailable.")
        if status("http://127.0.0.1:18767/birds/") != 200:
            raise RuntimeError("The private bookmark failed verification.")
    except BaseException:
        if (backup / "password.scrypt").exists():
            atomic(saved, (backup / "password.scrypt").read_bytes())
        else:
            saved.unlink(missing_ok=True)
        atomic(NGINX, before)
        run("/usr/sbin/nginx", "-t", "-c", str(NGINX))
        run("systemctl", "--user", "kill", "--kill-whom=main", "--signal=HUP", "bird-activity-demo.service")
        raise
    result = {"installed_utc": stamp, "release": release.name, "rollback_directory": str(backup),
              "previous_access_release": old_target, "username": USERNAME, "password": label,
              "anonymous_public_status": 401, "authenticated_public_status": 200, "private_bookmark_status": 200}
    atomic(ROOT / "installation.json", (json.dumps(result, indent=2) + "\n").encode())
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

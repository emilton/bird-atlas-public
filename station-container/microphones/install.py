"""Install one verified public/private dashboard pair and the microphone extension."""
import argparse
import fcntl
import grp
import ipaddress
from hashlib import sha256
import json
import os
import re
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import push_install

from dashboard_release import EDITIONS, MANIFEST, read, validate_release, verify_pair
from share_previews import preview_filter

HERE = Path(__file__).resolve().parent
HOME = Path.home()
BASE = HOME / ".local/share/bird-atlas-container"
ROOT = HOME / ".local/share/bird-atlas-microphones"
STATION = BASE / "current"
GATEWAY = HOME / ".config/bird-atlas-link/nginx.conf"
PUBLIC = HOME / ".config/bird-activity-demo/live-locations.conf"
RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
MARKER = "# Managed by the Bird Atlas microphone installer\n"
DISPLAY_BINDS = (
    ("atlas", "/opt/atlas/detector_settings.py", "atlas_detector_settings.py"),
    ("atlas", "/opt/atlas/screen_preview.py", "screen_preview.py"),
    ("display", "/opt/station-oled/station.py", "station.py"),
    ("display", "/opt/station-oled/display.py", "display.py"),
    ("display", "/opt/station-oled/screen_preview.py", "screen_preview.py"),
)
DISPLAY_FILES = tuple(sorted({name for _, _, name in DISPLAY_BINDS}))
RUNTIME_FILES = ("inputs.py", "server.py", "activity.py", "matches.py", "retain.py",
                 "station_activity.py", "station_status.py", "bird_taxonomy.py", "activity-species.json", "playback.py", "station_mode.py",
                 "portal_presence.py", "browsing_priority.py", "station_reset.py") + DISPLAY_FILES


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        try:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
            os.replace(out.name, path)
        finally:
            Path(out.name).unlink(missing_ok=True)


def point(target):
    link = ROOT / ".next"
    link.unlink(missing_ok=True)
    link.symlink_to(target)
    link.replace(ROOT / "current")


def gateway(action):
    for name, config, prefix in (("bird-atlas-link", GATEWAY, RUNTIME / "bird-atlas-link"),
                                 ("bird-activity-demo", PUBLIC.with_name("nginx.conf"), None)):
        if action == "check":
            command = ["/usr/sbin/nginx", "-t", "-c", str(config)]
            if prefix:
                command.extend(["-p", str(prefix)])
        else:
            command = ["systemctl", "--user", "kill", "--kill-whom=main", "--signal=HUP", name + ".service"]
        subprocess.run(command, check=True)


def compose():
    # The virtual display shares the recorder's network namespace.
    subprocess.run(["docker", "compose", "up", "--no-build", "--pull", "never", "--no-deps",
                    "--force-recreate", "-d", "atlas", "recorder", "display", "retention"], cwd=STATION, check=True)


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def containers():
    ids = output("docker", "ps", "-q").split()
    return json.loads(output("docker", "inspect", *ids)) if ids else []


def runtime_identity():
    return {c["Name"]: [c["Id"], c["State"]["StartedAt"]] for c in containers()
            if c["Name"].startswith("/bird-atlas-station-")}


def local_proxy():
    gateways = {network.get('Gateway') for container in containers()
                if container['Name'] == '/bird-atlas-station-atlas-1'
                for network in container.get('NetworkSettings', {}).get('Networks', {}).values()
                if network.get('Gateway')}
    if len(gateways) != 1:
        raise RuntimeError('Expected one Docker bridge gateway for the loopback-only station website.')
    address = ipaddress.ip_address(gateways.pop())
    if address.version != 4 or not address.is_private:
        raise RuntimeError('The local station proxy must use its private Docker bridge gateway.')
    return str(address)


def has_display_overlay(release):
    # Partial updates may retain a previous release's Compose template and backend.
    return "__RELEASE__/atlas_detector_settings.py:" in (release / "compose.yaml.in").read_text()


def runtime_mismatch(backend, release):
    """A static update may retain a different directory only when all runtime bytes match."""
    display = has_display_overlay(release)
    for name in RUNTIME_FILES:
        if not display and name in DISPLAY_FILES:
            continue
        mounted, expected = backend / name, release / name
        if not mounted.is_file() or not expected.is_file() or mounted.read_bytes() != expected.read_bytes():
            return name
    return None


def verify_runtime(release):
    running = containers()

    def mount(service, destination):
        matches = [item for container in running if container["Name"] == f"/bird-atlas-station-{service}-1"
                   for item in container["Mounts"] if item.get("Destination") == destination]
        if len(matches) != 1:
            raise RuntimeError(f"Expected one running {service} with a mount at {destination}.")
        return matches[0]

    recorder = mount("recorder", "/opt/microphones")
    backend = Path(recorder.get("Source", ""))
    if recorder.get("Type") != "bind" or not backend.is_absolute():
        raise RuntimeError("Expected one running recorder with a bound microphone backend.")
    different = runtime_mismatch(backend, release)
    if different:
        raise RuntimeError("Running backend does not match the verified release: " + different)
    if has_display_overlay(release):
        for service, destination, name in DISPLAY_BINDS:
            item = mount(service, destination)
            if (item.get("Type") != "bind" or item.get("RW") is not False or
                    item.get("Source") != str(backend / name)):
                raise RuntimeError(f"Expected {service} to use the verified read-only {name}.")
        atlas, display = mount("atlas", "/profile"), mount("display", "/profile")
        if (atlas.get("Type") != "volume" or display.get("Type") != "volume" or not atlas.get("Name")
                or display.get("Name") != atlas["Name"] or display.get("RW") is not False):
            raise RuntimeError("The display must share the station profile read-only.")


def verify():
    manifest = validate_release(ROOT / "current")
    checks = {"settings": True}
    if has_display_overlay(ROOT / "current"):
        checks["display"] = True
    deadline = time.monotonic() + 45
    while True:
        try:
            revision = verify_pair(manifest, **checks)
            items = json.loads(read("http://127.0.0.1:18767/api/microphones/settings")[1])
            if not any(item["id"] == "primary" for item in items):
                raise RuntimeError("The primary camera is missing.")
            if "push.js" in manifest["editions"]["private"]:
                local = json.loads(read("http://127.0.0.1:18767/api/push/config")[1])
                online = json.loads(read("http://127.0.0.1:8798/live/api/push/config")[1])
                if local != online or len(local.get("publicKey", "")) != 87:
                    raise RuntimeError("The notification sender did not pass verification.")
            break
        except (OSError, ValueError, KeyError, RuntimeError):
            if time.monotonic() >= deadline:
                raise RuntimeError("The public/private dashboard pair did not pass verification.")
            time.sleep(.5)
    verify_runtime(ROOT / "current")
    return revision


def static_locations(prefix, site, files, pages=None):
    types = {".html": "text/html", ".js": "application/javascript", ".css": "text/css",
             ".png": "image/png", ".jpg": "image/jpeg", ".mp3": "audio/mpeg", ".txt": "text/plain", ".json": "application/json"}
    lines = []
    for name in sorted(files):
        mime = types.get(Path(name).suffix)
        if not mime:
            raise ValueError("Unsupported dashboard asset: " + name)
        preview = preview_filter(site, pages[name]) if pages and name in {"index.html", "clip.html"} else ""
        lines.append(f'location = {prefix}{name} {{ alias {site}/{name}; default_type {mime}; ' + preview +
                     'add_header Cache-Control no-cache; add_header X-Content-Type-Options nosniff; '
                     'add_header Referrer-Policy no-referrer; add_header X-Frame-Options DENY; }')
    if any(name.startswith("atlas/species/images/") for name in files):
        lines.append(f'location ^~ {prefix}atlas/species/images/ {{ return 404; }}')
    return "\n".join(lines) + "\n"


def public_rules(original):
    return f"# Online reverse proxy for the one station website.\ninclude {ROOT}/current/public.conf;\n"


def public_methods(config):
    anchor = '        "POST:/live/settings-save" 1;'
    if anchor not in config:
        raise ValueError("Could not locate the online gateway's method allowlist.")
    missing = [f'        "POST:/live/api/microphones/{name}" 1;' for name in ("settings", "listen", "stop", "reset", "presence")
               if f'"POST:/live/api/microphones/{name}"' not in config]
    missing += [f'        "POST:/live/api/push/{name}" 1;' for name in ("subscribe", "unsubscribe", "stars", "test", "status")
                if f'"POST:/live/api/push/{name}"' not in config]
    config = config.replace(anchor, "\n".join([anchor, *missing]))
    # A new zone name allows a graceful reload: nginx cannot change the key of
    # an existing shared-memory zone while its previous workers are running.
    old = "    limit_req_zone $server_port zone=atlas_saves:1m rate=12r/m;"
    limits = ('    # Empty keys exempt reads; presence has its own browsing budget.\n'
              '    map $request_method $atlas_write_key {\n'
              '        default "";\n'
              '        POST $server_port;\n'
              '    }\n'
              '    limit_req_zone $atlas_write_key zone=atlas_save_posts:1m rate=12r/m;\n'
              '    limit_req_zone $atlas_write_key zone=atlas_presence:1m rate=120r/m;')
    if config.count(old) == 1 and "$atlas_write_key" not in config:
        return config.replace(old, old + "\n" + limits)
    if config.count(limits) != 1 or config.count(old) != 1:
        raise ValueError("Could not locate the online gateway's request budgets.")
    return config


def previous_metadata():
    records = sorted((BASE / "backups").glob("home-site-before-*/previous.json"),
                     key=lambda p: p.stat().st_mtime_ns, reverse=True)
    prior = json.loads(records[0].read_text()) if records else {
        "link": str(STATION.resolve().relative_to(BASE)),
        "image": output("docker", "image", "inspect", "bird-atlas-station:local", "--format", "{{.Id}}"),
    }
    if not (BASE / prior["link"]).is_dir():
        raise RuntimeError("The base station rollback release is missing.")
    return prior


def publish_rollback(backup, metadata):
    """Only a verified installation may become the retention script's rollback target."""
    metadata["verifiedAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    atomic(backup / "previous.json", (json.dumps(metadata, indent=2) + "\n").encode())


def recover_rollback(release, revision):
    """Finish a verified retry after a crash between switching sites and publishing previous.json."""
    backups = BASE / "backups"
    # Existing installers already wrote restore.json before switching the link.
    # Never resurrect an abandoned attempt over a later successful deployment.
    prefix = "home-site-before-dashboard-" + release.name.removeprefix("release-") + "-"
    restore = max(backups.glob(prefix + "*/restore.json"), default=None,
                  key=lambda p: p.stat().st_mtime_ns)
    if restore is None or (restore.parent / "previous.json").exists():
        return
    created = restore.stat().st_mtime_ns
    if any(p.stat().st_mtime_ns >= created for p in backups.glob("home-site-before-*/previous.json")):
        return
    metadata = json.loads(restore.read_text())
    if (metadata["dashboardRevision"] != revision or
            metadata["currentLink"] != str(STATION.resolve().relative_to(BASE)) or
            not (BASE / metadata["link"]).is_dir() or not metadata["image"]):
        raise RuntimeError("Interrupted installation has inconsistent rollback metadata. Cleanup stopped.")
    for key in ("microphonesLink", "rollbackBackendLink"):
        name = metadata.get(key)
        if name is not None and (Path(name).name != name or not name.startswith("release-") or
                                 not (ROOT / name).is_dir()):
            raise RuntimeError("Interrupted installation is missing its rollback release. Cleanup stopped.")
    for key in ("privateGateway", "publicLocations", "publicGateway", "gatewayRenderer", "composeOverride"):
        saved = metadata[key]
        if saved is not None and (Path(saved).parent != restore.parent or not Path(saved).is_file()):
            raise RuntimeError("Interrupted installation is missing its rollback configuration. Cleanup stopped.")
    previous = metadata["microphonesLink"]
    publish_rollback(restore.parent, metadata)
    cleanup_web_releases(release, ROOT / previous if previous else None)


def cleanup_web_releases(current, previous):
    # A backend mounted by a running recorder must survive static-only updates.
    mounted = [Path(m["Source"]).resolve() for c in containers() for m in c["Mounts"] if m["Type"] == "bind"]
    protected = [current.resolve(), *([previous.resolve()] if previous else []), *mounted]
    records = sorted((BASE / 'backups').glob('home-site-before-*/previous.json'),
                     key=lambda path: path.stat().st_mtime_ns, reverse=True)
    if records:
        backend = json.loads(records[0].read_text()).get('rollbackBackendLink')
        if backend:
            if Path(backend).name != backend or not backend.startswith('release-'):
                raise RuntimeError('Invalid rollback backend; cleanup stopped.')
            protected.append((ROOT / backend).resolve(strict=True))
    for path in ROOT.glob("release-*"):
        if path.is_symlink() or not path.is_dir() or any(p == path or path in p.parents for p in protected):
            continue
        shutil.rmtree(path)


def install(*, replace_platform=False):
    # Missing or mixed editions fail before any release pointer/configuration changes.
    manifest = validate_release(HERE)
    if has_display_overlay(HERE):
        for name in DISPLAY_FILES:
            if not (HERE / name).is_file():
                raise RuntimeError("Missing display runtime file: " + name)
    (STATION / "atlas/station_activity.py").stat()
    current = ROOT / "current"
    previous = current.resolve(strict=True) if current.is_symlink() else None
    expected = os.environ.get("BIRD_ATLAS_EXPECTED_DASHBOARD")
    if expected and previous:
        revision = json.loads((previous / MANIFEST).read_text())["revision"]
        if revision not in {expected, manifest["revision"]}:
            raise RuntimeError("The website changed during staging; rebuild from its current release.")
    state = ROOT / "state"
    state.mkdir(mode=0o700, exist_ok=True)
    cfg, public_cfg = GATEWAY.read_text(), PUBLIC.read_text()
    public_server = PUBLIC.with_name("nginx.conf")
    old_public_server = public_server.read_text()
    new_public_server = public_methods(old_public_server)
    renderer = STATION / "gateway/render.py"
    old_renderer = renderer.read_bytes()
    new_renderer = (HERE / "gateway-render.py").read_bytes()
    include = f"        include {ROOT}/current/private.conf;"
    anchor = "        location = / { return 302 /birds/; }"
    if include not in cfg and cfg.count(anchor) != 1:
        raise RuntimeError("Could not locate the private bookmark gateway.")
    override = STATION / "compose.override.yaml"
    old_override = override.read_text() if override.exists() else None
    if old_override is not None and not old_override.startswith(MARKER):
        raise RuntimeError("Merge this extension with the existing custom compose.override.yaml.")
    if previous:
        # Establish that the version being kept for rollback is serving both sites.
        if (previous / MANIFEST).is_file():
            verify_pair(validate_release(previous))
        else:
            for base in ("http://127.0.0.1:8798/live/", "http://127.0.0.1:18767/birds/"):
                if read(base)[0] != 200:
                    raise RuntimeError("The previous dashboard is not healthy.")
    has_push = "push.js" in manifest["editions"]["private"]
    runtime = push_install.prepare(ROOT, HERE) if has_push else None
    push_before = push_install.snapshot() if has_push else None
    files = sorted([*HERE.glob("*.py"), *([HERE / "push-requirements.txt"] if has_push else []), HERE / "activity-species.json", HERE / "private.conf.in",
                    HERE / "compose.yaml.in", HERE / "live-locations.conf", HERE / "microphone-controls.conf.in", HERE / MANIFEST,
                    *(HERE / "site" / name for name in manifest["editions"]["private"])])
    fingerprint = [(str(p.relative_to(HERE)), sha256(p.read_bytes()).hexdigest()) for p in files]
    digest = sha256(json.dumps(fingerprint, separators=(",", ":")).encode()).hexdigest()[:16]
    release = ROOT / ("release-" + digest)
    if not release.exists():
        with tempfile.TemporaryDirectory(dir=ROOT) as temp:
            stage = Path(temp) / "release"
            for src in files:
                dst = stage / src.relative_to(HERE)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dst)
            pages = {name: (stage / "site" / name).read_bytes() for name in ("index.html", "clip.html")}
            locations = static_locations("/birds/", current / "site", manifest["editions"]["private"], pages)
            private = (stage / "private.conf.in").read_text().replace("__SOCKET__", str(state / "control.sock"))
            private = private.replace("__PUSH_SOCKET__", str(state / "push/control.sock"))
            (stage / "private.conf").write_text(private.replace("__DASHBOARD_LOCATIONS__", locations))
            public = (stage / "live-locations.conf").read_text()
            public = public.replace("__PUSH_SOCKET__", str(state / "push/control.sock"))
            public = public.replace("# microphone-controls", (stage / "microphone-controls.conf.in").read_text()
                                    .replace("__MICROPHONE_SOCKET__", str(state / "control.sock")))
            (stage / "public.conf").write_text(public)
            validate_release(stage)
            stage.rename(release)
    validate_release(release)
    backend, atlas = release, STATION.resolve() / "atlas"
    mounted = re.search(r"^      - (/[^\n]+):/opt/microphones:ro$", old_override or "", re.M)
    if mounted and not replace_platform:
        prior = Path(mounted[1])
        if prior.parent == ROOT and runtime_mismatch(prior, release) is None:
            backend = prior
            # Preserve the station-module mount too: a base pointer change alone
            # must not restart inference during a dashboard update.
            old_atlas = re.search(r"^      - (/[^\n]+):/opt/station-site:ro$", old_override, re.M)
            if old_atlas and Path(old_atlas[1]).is_dir():
                atlas = Path(old_atlas[1])
    overlay = (HERE / "compose.yaml.in").read_text()
    for token, value in {"UID": os.getuid(), "GID": os.getgid(), "AUDIO_GID": grp.getgrnam("audio").gr_gid,
                         "STATE": state, "RELEASE": backend, "ATLAS": atlas,
                         "LOCAL_PROXY": local_proxy()}.items():
        overlay = overlay.replace("__" + token + "__", str(value))
    desired_override = MARKER + overlay
    desired_private = cfg if include in cfg else cfg.replace(anchor, include + "\n" + anchor)
    desired_public = public_rules(public_cfg)
    if (previous == release and old_renderer == new_renderer and old_public_server == new_public_server and
            (cfg, public_cfg, old_override) == (desired_private, desired_public, desired_override)):
        revision = verify()
        recover_rollback(release, revision)
        print("Both dashboards already serve verified revision " + revision, flush=True)
        return
    baseline = runtime_identity()
    prior_metadata = previous_metadata()
    backups = BASE / "backups"
    backups.mkdir(exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix="home-site-before-dashboard-" + digest + "-", dir=backups))
    (backup / "private-nginx.conf").write_text(cfg)
    (backup / "live-locations.conf").write_text(public_cfg)
    (backup / "public-nginx.conf").write_text(old_public_server)
    (backup / "gateway-render.py").write_bytes(old_renderer)
    if old_override is not None:
        (backup / "compose.override.yaml").write_text(old_override)
    if push_before and push_before["unit"] is not None:
        (backup / "bird-atlas-push.service").write_bytes(push_before["unit"])
    metadata = {"link": prior_metadata["link"], "image": prior_metadata["image"],
                "currentLink": str(STATION.resolve().relative_to(BASE)),
                "microphonesLink": previous.name if previous else None,
                "privateGateway": str(backup / "private-nginx.conf"),
                "publicLocations": str(backup / "live-locations.conf"),
                "publicGateway": str(backup / "public-nginx.conf"),
                "gatewayRenderer": str(backup / "gateway-render.py"),
                "composeOverride": str(backup / "compose.override.yaml") if old_override is not None else None,
                "dashboardRevision": manifest["revision"], "webOnly": old_override == desired_override}
    if prior_metadata.get('recorderImage'):
        metadata['recorderImage'] = prior_metadata['recorderImage']
    if mounted and Path(mounted[1]).parent == ROOT:
        metadata['rollbackBackendLink'] = Path(mounted[1]).name
    if push_before is not None:
        metadata["pushService"] = {"unit": str(backup / "bird-atlas-push.service") if push_before["unit"] is not None else None,
                                   "enabled": push_before["enabled"], "active": push_before["active"]}
    atomic(backup / "restore.json", (json.dumps(metadata, indent=2) + "\n").encode())
    (backup / "RESTORE.txt").write_text(
        "Under the base .home-release.lock followed by the microphone .install.lock, restore the microphone current link "
        "from microphonesLink, privateGateway, publicGateway and publicLocations to their original nginx paths, and composeOverride "
        "and gatewayRenderer to the active base release. Validate and reload both gateways. Only recreate atlas/recorder/display/retention if "
        "webOnly is false. The base current link is unchanged by a paired dashboard deployment; link/image protect its "
        "existing rollback version. If pushService is present, restore its unit and enabled/active state; "
        "keep state/push including vapid.pem and push.sqlite3. If releaseRetentionScript is present in previous.json, "
        "follow its cleanup-script backup's RESTORE.txt under the same base lock. Verify both websites before retention.\n")
    applied = False
    push_applied = False
    try:
        point(release.name)
        atomic(GATEWAY, desired_private.encode())
        atomic(PUBLIC, desired_public.encode())
        atomic(public_server, new_public_server.encode())
        atomic(renderer, new_renderer)
        gateway("check")
        atomic(override, desired_override.encode())
        subprocess.run(["docker", "compose", "config", "--quiet"], cwd=STATION, check=True)
        if old_override != desired_override:
            applied = True
            compose()
        if has_push:
            push_applied = True
            push_install.apply(ROOT, runtime)
        gateway("reload")
        revision = verify()
        if not applied and baseline != runtime_identity():
            raise RuntimeError("A station container restarted during a static dashboard update.")
    except BaseException:
        if previous:
            point(previous.name)
        else:
            current.unlink(missing_ok=True)
        atomic(GATEWAY, cfg.encode())
        atomic(PUBLIC, public_cfg.encode())
        atomic(public_server, old_public_server.encode())
        atomic(renderer, old_renderer)
        if old_override is None:
            override.unlink(missing_ok=True)
        else:
            atomic(override, old_override.encode())
        if applied:
            compose()
        if push_applied:
            push_install.restore(push_before)
        gateway("check")
        gateway("reload")
        raise
    publish_rollback(backup, metadata)
    cleanup_web_releases(release, previous)
    print("Public and private dashboards verified at revision " + revision, flush=True)
    print("Private bookmark: http://bird-atlas/; rollback: " + str(backup), flush=True)


def install_release_cleanup():
    """Update the shared timer script after health verification, under both locks."""
    source = HERE / "release_retention.py"
    data = source.read_bytes()
    target = HOME / ".local/bin/bird-atlas-release-retention.py"
    old = target.read_bytes() if target.exists() else None
    if old == data:
        return target
    old_mode = stat.S_IMODE(target.stat().st_mode) if old is not None else None
    backups = BASE / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix="release-retention-before-", dir=backups))
    if old is not None:
        atomic(backup / "previous.py", old)
    restore = {"script": str(target), "previous": str(backup / "previous.py") if old is not None else None,
               "mode": old_mode, "sha256": sha256(data).hexdigest()}
    atomic(backup / "previous.json", (json.dumps(restore, indent=2) + "\n").encode())
    (backup / "RESTORE.txt").write_text(
        "Hold the base .home-release.lock before restoring this cleanup script. "
        "Copy previous.py to script and restore mode from previous.json; if previous is null, remove script. "
        "Website releases, recordings and observation databases are unchanged.\n")
    records = sorted(backups.glob("home-site-before-*/previous.json"),
                     key=lambda p: p.stat().st_mtime_ns, reverse=True)
    record = records[0] if records else None
    original_metadata = record.read_bytes() if record else None
    metadata = json.loads(original_metadata) if record else None
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        atomic(target, data)
        target.chmod(0o755)
        if record:
            metadata["releaseRetentionScript"] = str(backup / "previous.json")
            atomic(record, (json.dumps(metadata, indent=2) + "\n").encode())
    except BaseException:
        if old is None:
            target.unlink(missing_ok=True)
        else:
            atomic(target, old)
            target.chmod(old_mode)
        if record:
            atomic(record, original_metadata)
        raise
    print("Release cleanup updated; rollback: " + str(backup), flush=True)
    return target


def run_release_cleanup(script):
    # The child acquires the deployment lock itself and rereads the latest
    # metadata. A competing health check must finish before deletion starts.
    subprocess.run([sys.executable, "-B", str(script), "--apply", "--grace-hours", "0",
                    "--wait-lock", "30"], check=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="verify the installed public/private pair without changing it")
    modes.add_argument("--replace-platform", action="store_true",
                       help="bind the current base and controller when replacing the full platform")
    args = parser.parse_args(argv)
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (BASE / ".home-release.lock").open("a") as release_lock, (ROOT / ".install.lock").open("a") as lock:
        fcntl.flock(release_lock, fcntl.LOCK_EX)
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.check:
            print("Public/private dashboard revision verified: " + verify(), flush=True)
        else:
            install(replace_platform=args.replace_platform)
            retention = install_release_cleanup()
    if not args.check:
        run_release_cleanup(retention)


if __name__ == "__main__":
    main()

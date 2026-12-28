"""Build the Pi website installer directly from the field guide and station sources."""
import argparse
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

HERE = Path(__file__).resolve().parent
DASHBOARD = HERE.parents[2] / "activity-mockup"
sys.path.insert(0, str(DASHBOARD))
from site_assets import activity_script, activity_styles, clip_page, clip_script, guide_navigation, portal_presence_support, station_mode_support
from station_pages import live_control, live_home, shared_assets, station_home
sys.path.insert(0, str(HERE.parents[1]))
from platform_release import manifest as platform_manifest

OUT = HERE.parents[2] / "output"
BUNDLE = OUT / "bird-atlas-pi.pyz"
PUSH = HERE.parents[2] / 'station-container/microphones'


def package(bundle, *, embedded=True):
    bundle.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=bundle.parent) as stage:
        dest = Path(stage) / bundle.name
        with ZipFile(OUT / "bird-atlas.zip") as source, ZipFile(dest, "w", ZIP_DEFLATED, compresslevel=5) as target:
            target.writestr('platform-build.json', json.dumps(platform_manifest(), indent=2) + '\n')
            index = source.read("bird-atlas/index.html").decode()
            shared, replacements = shared_assets(index)
            for name, data in shared.items():
                target.writestr(name, data)
            species = json.loads(source.read("bird-atlas/articles.json"))["species"]
            legacy_photos = {f"species/images/{code}.jpg" for code in species}
            assets = {
                "activity.js": activity_script(species).encode(),
                "activity.css": activity_styles().encode(),
                "clip.js": clip_script().encode(),
                "clip.css": (DASHBOARD / "clip.css").read_bytes(),
                "portal-presence.js": (DASHBOARD / "portal-presence.js").read_bytes(),
                "station-feed.js": (HERE / "station-feed.js").read_bytes(),
                "push.js": (PUSH / 'push.js').read_bytes().replace(b'__PUBLIC_ORIGIN__', b'https://atlas.example.invalid'),
            }
            target.writestr("site/index.html", live_home(DASHBOARD, assets, embedded=embedded))
            target.writestr("site/clip.html", portal_presence_support(clip_page(assets, embedded=embedded), embedded=embedded))
            # This always-open screen must never claim an embedded recorder pause.
            for name in ("display.html", "display.css", "display.js"):
                target.write(HERE / name, "site/" + name)
            for name, content in assets.items():
                target.writestr("site/" + name, content)
            for name in ("station_activity.py", "bird_taxonomy.py", "activity-species.json", "detector_settings.py", "screen_preview.py", "station_status.py", "live_audio.py", "auto_capture.py", "capture_settings.py", "station_reset.py", "native_push.py", "native_push_install.py", "retention.py", "station_mode.py", "portal_presence.py", "portal_priority.py", "thermal_settings.py", "thermal_control.py"):
                target.write(HERE.parent / name, name)
            for name in ('push.py', 'push_install.py', 'push-requirements.txt'):
                target.write(PUSH / name, name)
            target.write(PUSH / 'push-sw.js', 'site/push-sw.js')
            target.write(HERE.parent / 'wifi/portal.py', 'wifi-portal.py')
            for name in ('native_web.py', 'native_online.py', 'online_setup.py', 'image_defaults.py'):
                target.write(HERE.parent / name, name)
            target.write(HERE.parents[2] / 'station-container/access/access.py', 'web_access.py')
            for name in ('login.html', 'login.css', 'login.js'):
                target.write(HERE.parents[2] / 'public-bird-atlas/worker' / name, 'site/' + name)
            target.write(HERE.parents[2] / 'public-bird-atlas/worker/artwork/booper-woodland.png', 'site/login-art.png')
            target.write(PUSH / 'ios-alerts-example.jpg', 'site/assets/ios-alerts-example.jpg')
            target.writestr('site/manifest.json', json.dumps({'id':'/birds/', 'name':'Bird Atlas', 'short_name':'Bird Atlas',
                'start_url':'/birds/#station/day', 'scope':'/', 'display':'standalone', 'theme_color':'#183c34',
                'icons':[{'src':'/birds/assets/norcar.png','sizes':'256x256','type':'image/png'}]}))
            target.write(HERE.parent / "peripherals/bird-atlas-portal-priority@.service", "bird-atlas-portal-priority@.service")
            target.write(HERE.parent / "peripherals/bird-atlas-thermal@.service", "bird-atlas-thermal@.service")
            target.write(HERE.parents[2] / "station-container/microphones/playback.py", "playback.py")
            target.write(DASHBOARD / "detector-birds.json", "detector-birds.json")
            for path in sorted((DASHBOARD / "assets").iterdir()):
                if path.is_file() and not path.name.startswith("."):
                    target.write(path, "site/assets/" + path.name)
            panel = (PUSH / 'push-settings.html').read_text().replace('__PUBLIC_ORIGIN__', 'https://atlas.example.invalid/birds')
            panel = panel.replace('<span id="push-online-row">', '<span id="push-online-row" hidden>')
            for name in ("settings", "status"):
                page = live_control(name, assets, embedded=embedded, phone_panel=panel)
                target.writestr(f"site/atlas/{name}.html", page)
            for member in source.infolist():
                path = PurePosixPath(member.filename).relative_to("bird-atlas")
                if str(path) in legacy_photos:
                    continue
                data = source.read(member)
                if path.suffix == ".html":
                    page = guide_navigation(data.decode(), path, "station")
                    prefix = "../" * (len(path.parts) - 1)
                    for original, template in replacements.items():
                        if page.count(original) != 1:
                            raise ValueError(f"{path} has a different stylesheet or search catalog")
                        page = page.replace(original, template.replace("@", prefix))
                    data = portal_presence_support(station_mode_support(page.replace('preload="metadata"', 'preload="none"'), embedded=embedded), embedded=embedded).encode()
                target.writestr("site/atlas/" + str(path), data)
            target.write(HERE / "server.py", "server.py")
            target.write(HERE / "idle_http.py", "idle_http.py")
            target.write(HERE / "install.py", "__main__.py")
        with ZipFile(dest) as completed:
            if completed.testzip() is not None:
                raise ValueError("Pi bundle failed its integrity check")
        with dest.open("rb") as stream:
            digest = sha256()
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        checksum = dest.with_suffix(".pyz.sha256")
        checksum.write_text(f"{digest.hexdigest()}  {bundle.name}\n")
        dest.replace(bundle)
        checksum.replace(bundle.with_suffix(".pyz.sha256"))
        print(f"{bundle} ({bundle.stat().st_size:,} bytes)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=BUNDLE)
    parser.add_argument("--embedded", action=argparse.BooleanOptionalAction, default=True,
                        help="start in embedded mode; saved Settings can change it (default: enabled for Pi)")
    args = parser.parse_args()
    package(args.output, embedded=args.embedded)

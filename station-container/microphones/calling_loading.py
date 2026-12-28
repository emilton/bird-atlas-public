"""Package the listening game and log default from an installed release."""
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import tarfile

from dashboard_release import MANIFEST, REVISION, release_manifest, validate_release

ROOT = Path(__file__).resolve().parents[2]


def sync_block(installed, source, pattern):
    """Copy one game-related template block, retaining surrounding installed code."""
    block = re.compile(pattern, re.M | re.S)
    matches = list(block.finditer(source))
    if len(matches) != 1 or len(list(block.finditer(installed))) != 1:
        raise ValueError("Expected one game block in both templates: " + pattern)
    return block.sub(lambda _: matches[0][0], installed)


def update_installed(root):
    previous = validate_release(root)
    if previous["schema"] != 2:
        raise ValueError("A single-site installed release is required")
    expected = previous["editions"]["private"]
    pages = {name: REVISION.sub(b"", (root / "site" / name).read_bytes())
             if name.endswith(".html") else (root / "site" / name).read_bytes()
             for name in expected}
    dashboard = ROOT / "activity-mockup"
    source = (dashboard / "activity.js").read_text()
    script = sync_block(pages["activity.js"].decode(), (dashboard / "booper.js").read_text(),
                        r"^function createBooper\(atlasRoot\) \{.*?^\}")
    for pattern in (r"^function applyStationMode\(mode\) \{.*?^\}", r"^function readView\(\) \{.*?^\}",
                    r"^if \(onPi\) \{\n.*?^  startStationFeed\(\);\n\}"):
        script = sync_block(script, source, pattern)
    pages["activity.js"] = script.encode()
    image = "assets/booper-woodland.png"
    styles = (dashboard / "booper.css").read_text()
    marker = styles.splitlines()[0]
    installed_styles = pages["activity.css"].decode()
    if installed_styles.count(marker) != 1:
        raise ValueError("Expected one installed listening-game stylesheet")
    styles = styles.replace(image, image + "?v=" + expected[image][:16])
    pages["activity.css"] = (installed_styles.split(marker)[0] + styles).encode()
    preload = ('<link rel="preload" as="image" href="' + image + '?v=' + expected[image][:16] +
               '" fetchpriority="high" data-calling-background>')
    template = (dashboard / "index.html").read_text()
    warmup = re.search(r'<script data-calling-warmup>.*?</script>', template, re.S)
    if not warmup:
        raise ValueError("The game warmup script is missing")
    home = re.sub(r'<link\b[^>]*\bdata-calling-background[^>]*>\s*', '', pages["index.html"].decode())
    home = re.sub(r'<script data-calling-warmup>.*?</script>\s*', '', home, flags=re.S)
    home = sync_block(home, template, r'<!--booper:start-->.*?<!--booper:end-->')
    home = sync_block(home, template, r'<select id="log-sort">.*?</select>')
    pages["index.html"] = home.replace('</title>', '</title>' + preload + warmup[0], 1).encode()
    for name in pages:
        if name.endswith('.html'):
            for asset in ("activity.js", "activity.css"):
                old_url = (asset + '?v=' + expected[asset][:16]).encode()
                new_url = (asset + '?v=' + sha256(pages[asset]).hexdigest()[:16]).encode()
                pages[name] = pages[name].replace(old_url, new_url)
    files = {"private": pages, "public": dict(pages)}
    manifest = release_manifest(files)
    if "platform" in previous:
        manifest["platform"] = previous["platform"]
    return files, manifest


def build(output, installed_release):
    files, manifest = update_installed(installed_release)
    with tarfile.open(output, "w:gz") as tar:
        contents = {"site/" + name: data for name, data in files["private"].items()}
        contents[MANIFEST] = (json.dumps(manifest, indent=2) + "\n").encode()
        for name, data in contents.items():
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode = len(data), 0o644
            tar.addfile(entry, io.BytesIO(data))
        for path in sorted(installed_release.iterdir()):
            if path.is_file() and path.name not in {MANIFEST, "private.conf", "public.conf"}:
                tar.add(path, arcname=path.name)
    print(output)

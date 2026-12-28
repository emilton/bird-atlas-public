"""Package public access verification without replacing the installed website or recorder."""
import io
from pathlib import Path
import tarfile

from dashboard_release import MANIFEST, validate_release

HERE = Path(__file__).resolve().parent


def build(output, installed_release):
    manifest = validate_release(installed_release)
    payload = {"site/" + name: (installed_release / "site" / name).read_bytes()
               for name in manifest["editions"]["private"]}
    payload[MANIFEST] = (installed_release / MANIFEST).read_bytes()
    for path in installed_release.iterdir():
        if path.is_file() and path.name not in {MANIFEST, "private.conf", "public.conf"}:
            payload[path.name] = path.read_bytes()
    for name in ("dashboard_release.py", "access_check.py"):
        payload[name] = (HERE / name).read_bytes()
    with tarfile.open(output, "w:gz") as archive:
        for name, data in payload.items():
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode = len(data), 0o644
            archive.addfile(entry, io.BytesIO(data))
    print(output)

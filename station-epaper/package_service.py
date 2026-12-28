"""Package the Pi e-paper service, native portraits and artwork credits."""
import argparse
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parent.parent
SOURCE = Path(__file__).resolve().parent


def _release_file(info):
    """Build the same public file headers regardless of account, umask or checkout date."""
    if not info.isfile():
        raise ValueError(f"Expected regular display file: {info.name}")
    info.uid = info.gid = info.mtime = 0
    info.uname = info.gname = ""
    info.pax_headers = {}
    info.mode = 0o644
    return info


def _prepared_portraits(masters):
    """Keep approved pixels intact, even on a build host without Pillow."""
    directory = ROOT / "bird-emoji/epaper"
    manifest = directory / "manifest.json"
    if not manifest.exists() and not any(directory.glob("*-104.png")):
        return {}
    prepared = {}
    try:
        records = json.loads(manifest.read_text())
        if not isinstance(records, dict):
            raise ValueError(f"Invalid manifest {manifest}")
        for code in masters.keys() - records.keys():
            if (directory / f"{code}-104.png").exists():
                raise ValueError(f"Missing e-paper manifest entry for {code}")
        for code, hashes in records.items():
            if code not in masters:
                raise ValueError(f"Missing color master for {code}")
            path = directory / f"{code}-104.png"
            data = path.read_bytes()
            if hashes != {"source": sha256(masters[code].read_bytes()).hexdigest(),
                          "portrait": sha256(data).hexdigest()}:
                raise ValueError(f"Stale or damaged artwork for {code}")
            prepared[code] = data
    except (OSError, ValueError) as exc:
        raise ValueError(f"{exc}. Rebuild with python3 -B bird-emoji/build_epaper.py") from exc
    return prepared


def add_epaper_portraits(archive):
    masters = {p.name.removesuffix("-256.png"): p
               for p in sorted((ROOT / "bird-emoji/web").glob("*-256.png"))}
    for code, data in sorted(_prepared_portraits(masters).items()):
        member = tarfile.TarInfo(f"birdnet-oled/bird-emoji/epaper/{code}-104.png")
        member.size = len(data)
        archive.addfile(member, io.BytesIO(data))
        del masters[code]
    if not masters:
        return

    # New codes without a reviewed portrait still support the original fallback.
    try:
        from PIL import Image
    except ModuleNotFoundError as exc:
        if exc.name != "PIL":
            raise
        # Minimal build hosts can defer conversion to the Pi's Pillow install.
        for source in masters.values():
            archive.add(source, arcname=Path("birdnet-oled") / source.relative_to(ROOT), filter=_release_file)
        return

    from epaper_art import SIZE, make_portrait
    for code, source in masters.items():
        member = tarfile.TarInfo(f"birdnet-oled/bird-emoji/epaper/{code}-{SIZE}.png")
        data = io.BytesIO()
        with Image.open(source) as master:
            make_portrait(master).save(data, format="PNG")
        member.size = data.tell()
        data.seek(0)
        archive.addfile(member, data)


def build(output=None):
    output = Path(output) if output is not None else ROOT / "output" / SOURCE.name / "birdnet-oled.tar.gz"
    output.parent.mkdir(parents=True, exist_ok=True)
    files = [SOURCE / name for name in (
        "epaper.py", "epaper_layout.py", "epaper_art.py", "EPAPER.md",
        "call_replay.py", "replay_sun.py",
        "fonts/Literata.ttf", "fonts/OFL-Literata.txt",
        "station.py", "pending_detections.py", "display.py", "wifi.py", "spectrogram.py", "screen_preview.py",
        "birdnet-oled@.service", "birdnet-oled.conf.example", "README.md",
    )]
    files.extend(sorted((ROOT / "regional-packs").glob("*/species.json")))
    files.append(ROOT / "bird-emoji/credits.json")
    # A failed artwork check must not replace a previously usable bundle.
    with TemporaryDirectory(dir=output.parent) as tmp:
        staged = Path(tmp) / output.name
        with staged.open("wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as stream, \
                tarfile.open(fileobj=stream, mode="w") as archive:
            for source in files:
                # The installed service path is stable across source checkouts.
                rel = (Path("station-oled") / source.relative_to(SOURCE) if source.is_relative_to(SOURCE)
                       else source.relative_to(ROOT))
                archive.add(source, arcname=Path("birdnet-oled") / rel, filter=_release_file)
            add_epaper_portraits(archive)
            archive.add(ROOT / "birdnet-go/internal/openfauna/data/aliases.json",
                        arcname="birdnet-oled/station-oled/aliases.json", filter=_release_file)
            archive.add(ROOT / "station-lab/pi-kit/bird_taxonomy.py",
                        arcname="birdnet-oled/station-oled/bird_taxonomy.py", filter=_release_file)
            archive.add(ROOT / "station-lab/pi-kit/portal_presence.py",
                        arcname="birdnet-oled/station-oled/portal_presence.py", filter=_release_file)
        staged.replace(output)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    print(build(parser.parse_args().output))

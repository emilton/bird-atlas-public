"""Bundle the station drivers with dependencies staged for the target Raspberry Pi OS."""
import argparse
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def build(dependencies, output=None):
    if not any((dependencies / "wheels").glob("gpiod-2.3.0-*.whl")):
        raise ValueError("Missing offline gpiod 2.3.0 wheel for the target Python/ARM64 platform")
    output = Path(output) if output is not None else ROOT / "output/bird-atlas-peripherals-arm64.tar.gz"
    output.parent.mkdir(parents=True, exist_ok=True)
    oled_bundle = output.parent / "birdnet-oled.tar.gz"
    subprocess.run([sys.executable, ROOT / "station-oled/package_service.py", "--output", oled_bundle], check=True)
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "bird-atlas-peripherals"
        (dest / "units").mkdir(parents=True)
        for unit in HERE.glob("bird-atlas-*"):
            shutil.copy2(unit, dest / "units")
        shutil.copy2(HERE / "install.sh", dest)
        shutil.copy2(HERE.parent / "auto_capture.py", dest)
        shutil.copy2(HERE.parent / "recorder_config.py", dest)
        shutil.copy2(HERE.parent / "recorder_lifecycle.py", dest)
        for name in ("portal_presence.py", "portal_priority.py", "station_mode.py", "thermal_settings.py", "thermal_control.py", "memory_policy.py"):
            shutil.copy2(HERE.parent / name, dest)
        shutil.copy2(HERE / "bird-atlas-portal-priority@.service", dest)
        shutil.copy2(HERE / "bird-atlas-thermal@.service", dest)
        shutil.copy2(oled_bundle, dest)
        shutil.copytree(HERE.parent / "codec-zero", dest / "codec-zero",
                        ignore=shutil.ignore_patterns("__pycache__", ".*"))
        for dirname, pattern in (("debs", "*.deb"), ("wheels", "*.whl")):
            items = sorted((dependencies / dirname).glob(pattern))
            if not items:
                raise ValueError(f"Missing offline {dirname} in {dependencies}")
            (dest / dirname).mkdir()
            for item in items:
                shutil.copy2(item, dest / dirname)
        files = sorted(p for p in dest.rglob("*") if p.is_file())
        (dest / "SHA256SUMS").write_text("".join(
            f"{sha256(p.read_bytes()).hexdigest()}  {p.relative_to(dest)}\n" for p in files))
        with tarfile.open(output, "w:gz") as package:
            package.add(dest, arcname=dest.name)
    output.with_suffix(".gz.sha256").write_text(f"{sha256(output.read_bytes()).hexdigest()}  {output.name}\n")
    print(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dependencies", type=Path, help="directory with verified debs/ and wheels/")
    parser.add_argument("--output", type=Path, help="write an isolated bundle without replacing another release")
    args = parser.parse_args()
    build(args.dependencies, args.output)

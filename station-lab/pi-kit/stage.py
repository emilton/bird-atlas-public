#!/usr/bin/env python3
"""Assemble a relocatable test kit from the pinned build and local source media."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import wave
import zipfile

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
ROOT = LAB.parent
sys.path.insert(0, str(LAB))
from platform_release import manifest as platform_manifest
import lab
from build_cache import cache_lock, checked_metadata
REPO = ROOT / "birdnet-go"
DATA = Path("internal/classifier/data")
LABELS = DATA / "labels/V2.4/BirdNET_GLOBAL_6K_V2.4_Labels_en_us.txt"
CALLS = ("amecro", "grhowl", "blujay", "norcar", "houfin", "daejun")


def digest(path):
    with path.open("rb") as src:
        h = hashlib.sha256()
        for chunk in iter(lambda: src.read(1024 * 1024), b""):
            h.update(chunk)
        return h.hexdigest()


def copy(src, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)


def fixtures(dest, ffmpeg):
    dest.mkdir(parents=True, exist_ok=True)
    media = ROOT / "field-guide"
    catalog = json.loads((media / "data/audio.json").read_text())
    entries = []
    for code in (*CALLS, "silence"):
        path = dest / (code + ".wav")
        pcm = b""
        item = {"id": code, "file": path.name, "kind": "silence", "expected": None}
        if code in CALLS:
            record = catalog[code]
            src = media / "media" / record["path"]
            if digest(src) != record["sha256"]:
                raise ValueError(f"Source checksum mismatch for {src}")
            # The owl source has a malformed trailing MP3 frame past the chosen excerpt.
            seconds = 15 if code == "grhowl" else 18
            pcm = subprocess.check_output([ffmpeg, "-nostdin", "-xerror", "-v", "error", "-i", src,
                      "-t", str(seconds), "-ar", "48000", "-ac", "1", "-f", "s16le", "-"])
            if not pcm:
                raise ValueError(f"Empty decode: {src}")
            item.update(kind="call", expected=record["sourceScientificName"], common_name=record["sourceSpecies"],
                        recorder=record["recorder"], source_url=record["sourceURL"], source_sha256=record["sha256"],
                        license=record["license"], license_url=record["licenseURL"],
                        edits=f"First {seconds} seconds at most, decoded to mono 48 kHz PCM with silence added before and after.")
        with wave.open(str(path), "wb") as out:
            out.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
            out.writeframes(bytes(2 * 96000) + pcm + bytes(20 * 96000 - len(pcm)))
        item.update(seconds=22, sha256=digest(path))
        entries.append(item)
    src = REPO / "soundscape.wav"
    copy(src, dest / src.name)
    with wave.open(str(src)) as wav:
        duration = wav.getnframes() / wav.getframerate()
    baseline = json.loads((LAB / "baseline-macos-arm64.json").read_text())
    if digest(src) != baseline["files_sha256"]["recording"]:
        raise ValueError("The mixed recording differs from the pinned reference")
    reference = next(r for r in baseline["replays"] if r["overlap_s"] == 1.5)
    entries.append(dict(id="soundscape", file=src.name, kind="mixed", seconds=duration,
                        reference_hits=[[h["start_s"], h["species"]] for h in reference["hits"]],
                        expected=None, sha256=digest(src), source_url="https://github.com/tphakala/birdnet-go/blob/2185590c83cb21811d57efcdd1ac11d81acc6244/soundscape.wav",
                        edits="Unmodified upstream replay for continuity with prior station benchmarks."))
    (dest / "manifest.json").write_text(json.dumps(entries, indent=2) + "\n")


def cached_fixtures(source, dest):
    """Reuse checked PCM fixtures without requiring a host FFmpeg installation."""
    entries = json.loads((source / 'manifest.json').read_text())
    if {entry['id'] for entry in entries} != {*CALLS, 'silence', 'soundscape'}:
        raise ValueError('The cached replay fixture set is incomplete')
    for entry in entries:
        name = entry['file']
        if name != entry['id'] + '.wav' or Path(name).name != name:
            raise ValueError('Unexpected replay fixture path')
        path = source / name
        if path.is_symlink() or digest(path) != entry['sha256']:
            raise ValueError('Cached replay checksum mismatch: ' + name)
        copy(path, dest / name)
    copy(source / 'manifest.json', dest / 'manifest.json')


def stage(target, dest, ffmpeg=None, build=None, fixture_source=None):
    with cache_lock(LAB / '.cache/pi-build'):
        selected = Path(build or LAB / '.cache/pi-build' / target).resolve(strict=True)
        expected = build_inputs()
        meta, stamp = checked_metadata(selected, target, expected)
        _stage(target, dest, ffmpeg, selected, fixture_source, meta)
        # Publication is the caller's next step. Reject source or cache drift
        # before it can publish an archive/image assembled from mixed revisions.
        if build_inputs() != expected or digest(selected / 'build.json') != stamp:
            raise ValueError('Native build inputs changed during packaging')
        for name, checksum in meta['binaries'].items():
            if digest(selected / name) != checksum or digest(dest / 'bin' / name) != checksum:
                raise ValueError('Native binary changed during packaging: '+name)


def build_inputs():
    return {'source': lab.source_info(REPO), 'go': lab.GO_VERSION,
            'build_tags': lab.TAGS, 'onnxruntime': lab.runtime_version(REPO),
            'api_listener': '127.0.0.1',
            'replay_sha256': digest(LAB / 'replay_test.go'),
            'hour_sweep_sha256': digest(LAB / 'hour_sweep_test.go')}


def _stage(target, dest, ffmpeg, build, fixture_source, meta):
    for name, checksum in meta["binaries"].items():
        if digest(build / name) != checksum:
            raise ValueError(f"Binary checksum mismatch: {name}")
        copy(build / name, dest / "bin" / name)
    copy(build / "build.json", dest / "build.json")
    for path in (DATA / "BirdNET_INT8_ARM.onnx", DATA / "BirdNET_MData_V2.onnx", LABELS):
        copy(REPO / path, dest / path)
    lib = LAB / ".cache" / target / ("ort-" + meta["onnxruntime"])
    pins = {}
    for line in (REPO / "scripts/onnxruntime-pins.sha256").read_text().splitlines():
        if line and not line.startswith("#"):
            checksum, label = line.split()
            pins[label] = checksum
    prefix = meta["onnxruntime"] + "/" + target + "/"
    libraries = [key[len(prefix):] for key in pins if key.startswith(prefix)]
    if not libraries:
        raise ValueError(f"No upstream runtime pins for {prefix}")
    for name in libraries:
        path = (lib / name).resolve(strict=True)
        if digest(path) != pins[prefix + name]:
            raise ValueError(f"Runtime checksum mismatch for {path}")
        copy(path, dest / "lib" / path.name)
    copy(REPO / "LICENSE", dest / "licenses/BirdNET-Go.txt")
    copy(REPO / "LICENSES.md", dest / "licenses/BirdNET-Go-dependencies.md")
    runtime = LAB / ".cache/linux-arm64" / ("ort-" + meta["onnxruntime"] + ".download")
    archive = runtime / ("microsoft.ml.onnxruntime." + meta["onnxruntime"] + ".nupkg")
    if digest(archive) != pins[archive.name]:
        raise ValueError(f"Runtime archive checksum mismatch for {archive}")
    with zipfile.ZipFile(archive) as package:
        for name in ("LICENSE", "ThirdPartyNotices.txt"):
            (dest / "licenses" / ("ONNXRuntime-" + name)).write_bytes(package.read(name))
    if fixture_source is not None:
        cached_fixtures(fixture_source, dest / 'fixtures')
    elif ffmpeg:
        fixtures(dest / "fixtures", ffmpeg)
    else:
        raise ValueError('Supply FFmpeg or a verified fixture directory')
    for name in ("station.py", "live.py", "retention.py", "bird_taxonomy.py", "graph.py", "detector_settings.py", "station_status.py", "station_mode.py", "portal_presence.py", "portal_priority.py", "thermal_settings.py", "thermal_control.py", "live_audio.py", "screen_preview.py", "auto_capture.py", "recorder_config.py", "recorder_lifecycle.py", "image_defaults.py", "bird-atlas-settings.service", "README.md"):
        copy(HERE / name, dest / name)
    copy(LAB.parent / "field-guide/assets/mast.css", dest / "mast.css")
    for name in ("detector.html", "settings.html", "status.html", "station.css", "detector-birds.json"):
        copy(LAB.parent / "activity-mockup" / name, dest / name)
    copy(LAB / "pi_baseline.py", dest / "pi_baseline.py")
    if target == "linux-arm64":
        codec = HERE / "codec-zero"
        for path in [codec / "README.md", codec / "codec_zero.py", codec / "mqtt_setup.py", *sorted(codec.glob("Codec_Zero_*.state"))]:
            copy(path, dest / "codec-zero" / path.name)
    if meta.get("hour_sweep_sha256"):
        for name in ("hour_benchmark.py", "thermal_limit.py", "summarize_hour.py"):
            copy(LAB / name, dest / name)
    (dest / 'platform-build.json').write_text(json.dumps(platform_manifest(native_build=meta), indent=2) + '\n')
    checksum = dest / "SHA256SUMS"
    checks = [digest(p) + "  " + str(p.relative_to(dest)) for p in sorted(dest.rglob("*"))
              if p.is_file() and p != checksum]
    checksum.write_text("\n".join(checks) + "\n")


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--target", required=True, choices=["darwin-arm64", "linux-arm64"])
    args.add_argument("--dest", type=Path, required=True, help="A new directory")
    inputs = args.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--ffmpeg")
    inputs.add_argument("--fixtures", type=Path, help="verified PCM fixture directory from an earlier kit")
    args.add_argument("--build", type=Path, help="prebuilt binary directory for this target")
    opts = args.parse_args()
    opts.dest.mkdir(parents=True, exist_ok=False)
    stage(opts.target, opts.dest.resolve(), opts.ffmpeg, opts.build, opts.fixtures)

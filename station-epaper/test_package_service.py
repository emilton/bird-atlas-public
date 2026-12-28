"""Verify the Pi receives either final one-bit portraits or their source artwork."""
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import package_service


class PackageServiceTests(unittest.TestCase):
    def test_public_bundle_is_reproducible_and_does_not_identify_the_builder(self):
        with TemporaryDirectory() as tmp:
            one = package_service.build(Path(tmp) / "one.tar.gz")
            two = package_service.build(Path(tmp) / "another-name.tar.gz")
            self.assertEqual(one.read_bytes(), two.read_bytes())
            self.assertEqual(one.read_bytes()[3:8], bytes(5))  # No gzip filename or timestamp.
            with tarfile.open(one) as archive:
                members = archive.getmembers()
                self.assertEqual(len(members), len(set(archive.getnames())))
                for entry in members:
                    self.assertTrue(entry.isfile(), entry.name)
                    self.assertEqual((entry.uid, entry.gid, entry.uname, entry.gname, entry.mtime,
                                      entry.mode, entry.pax_headers), (0, 0, "", "", 0, 0o644, {}), entry.name)

    def test_packaged_portraits_cover_all_masters(self):
        try:
            from PIL import Image
        except ModuleNotFoundError:
            Image = None

        root = package_service.ROOT
        masters = {p.name.removesuffix("-256.png")
                   for p in (root / "bird-emoji/web").glob("*-256.png")}
        self.assertIn("bkcchi", masters)
        native = root / "bird-emoji/epaper"
        self.assertEqual(set(json.loads((native / "manifest.json").read_text())), masters)
        approved = root / "bird-emoji/epaper-masters"
        for code in ("norcar", "bkcchi", "blujay", "amecro", "brnowl", "belkin1"):
            name = f"{code}-104.png"
            self.assertEqual((native / name).read_bytes(), (approved / name).read_bytes(), code)
        with TemporaryDirectory() as tmp:
            with patch.dict(sys.modules, {"PIL": None, "numpy": None}):
                bundle = package_service.build(Path(tmp) / "display.tar.gz")
            with tarfile.open(bundle) as archive:
                names = set(archive.getnames())
                aliases = json.load(archive.extractfile("birdnet-oled/station-oled/aliases.json"))
                self.assertEqual(aliases["Accipiter gentilis"], "Astur gentilis")
                self.assertEqual({Path(name).name for name in names if name.endswith(".py")}, {
                    "station.py", "pending_detections.py", "display.py", "wifi.py", "spectrogram.py", "screen_preview.py",
                    "epaper.py", "epaper_art.py", "epaper_layout.py", "bird_taxonomy.py", "portal_presence.py",
                    "call_replay.py", "replay_sun.py",
                })
                self.assertFalse(any("/bird-emoji/oled/" in name for name in names))
                self.assertFalse(any("/bird-emoji/web/" in name for name in names))
                for filename in ("Literata.ttf", "OFL-Literata.txt"):
                    relative = "station-oled/fonts/" + filename
                    self.assertEqual(archive.extractfile("birdnet-oled/" + relative).read(),
                                     (package_service.SOURCE / "fonts" / filename).read_bytes())
                prefix = "birdnet-oled/bird-emoji/epaper/"
                self.assertEqual({name for name in names if name.startswith(prefix)},
                                 {f"{prefix}{code}-104.png" for code in masters})
                for code in sorted(masters):
                    with self.subTest(code=code):
                        data = archive.extractfile(f"{prefix}{code}-104.png").read()
                        self.assertEqual(data, (native / f"{code}-104.png").read_bytes())
                        if Image is not None:
                            with Image.open(io.BytesIO(data)) as image:
                                self.assertEqual((image.format, image.mode, image.size),
                                                 ("PNG", "1", (104, 104)))
                                self.assertEqual(image.getextrema(), (0, 255))

    def test_unlisted_master_can_be_rendered_with_pillow(self):
        try:
            from PIL import Image
        except ModuleNotFoundError:
            self.skipTest("Rendering new artwork requires Pillow")
        from epaper_art import make_portrait

        original = package_service.ROOT / "bird-emoji/web/bkcchi-256.png"
        with TemporaryDirectory() as tmp, patch.object(package_service, "ROOT", Path(tmp)):
            web = Path(tmp) / "bird-emoji/web"
            web.mkdir(parents=True)
            (web / "new-256.png").write_bytes(original.read_bytes())
            bundle = Path(tmp) / "portraits.tar"
            with tarfile.open(bundle, "w") as archive:
                package_service.add_epaper_portraits(archive)
            with tarfile.open(bundle) as archive, Image.open(original) as master:
                data = archive.extractfile("birdnet-oled/bird-emoji/epaper/new-104.png").read()
                with Image.open(io.BytesIO(data)) as image:
                    self.assertEqual(image.tobytes(), make_portrait(master).tobytes())

    def test_rejects_stale_missing_or_damaged_artwork(self):
        with TemporaryDirectory() as tmp, patch.object(package_service, "ROOT", Path(tmp)):
            art = Path(tmp) / "bird-emoji"
            source = art / "web/sample-256.png"
            native = art / "epaper/sample-104.png"
            manifest = native.parent / "manifest.json"
            source.parent.mkdir(parents=True)
            native.parent.mkdir()
            files = {source: b"original", native: b"approved"}
            files[manifest] = json.dumps({"sample": {
                "source": sha256(files[source]).hexdigest(),
                "portrait": sha256(files[native]).hexdigest(),
            }}).encode()
            source.write_bytes(files[source])
            native.write_bytes(files[native])
            manifest.write_text("{}")
            with self.assertRaisesRegex(ValueError, "Missing e-paper manifest entry"):
                package_service._prepared_portraits({"sample": source})
            for path in files:
                for missing in (False, True):
                    with self.subTest(path=path.name, missing=missing):
                        for name, data in files.items():
                            name.write_bytes(data)
                        if missing:
                            path.unlink()
                        else:
                            path.write_bytes(b"changed")
                        with tarfile.open(fileobj=io.BytesIO(), mode="w") as archive:
                            with self.assertRaisesRegex(ValueError, "bird-emoji/build_epaper.py"):
                                package_service.add_epaper_portraits(archive)

    def test_artwork_error_preserves_previous_bundle(self):
        with TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "previous.tar.gz"
            bundle.write_bytes(b"previous version")
            with patch.object(package_service, "add_epaper_portraits", side_effect=ValueError):
                with self.assertRaises(ValueError):
                    package_service.build(bundle)
            self.assertEqual(bundle.read_bytes(), b"previous version")

    def test_without_pillow_includes_only_the_large_web_masters(self):
        with TemporaryDirectory() as tmp, patch.object(package_service, "ROOT", Path(tmp)):
            web = Path(tmp) / "bird-emoji/web"
            web.mkdir(parents=True)
            (web / "sample-256.png").write_bytes(b"original")
            (web / "sample-thumbnail.png").write_bytes(b"small")
            bundle = Path(tmp) / "portraits.tar"
            with tarfile.open(bundle, "w") as archive, patch.dict(sys.modules, {"PIL": None}):
                package_service.add_epaper_portraits(archive)
            with tarfile.open(bundle) as archive:
                name = "birdnet-oled/bird-emoji/web/sample-256.png"
                self.assertEqual(archive.getnames(), [name])
                self.assertEqual(archive.extractfile(name).read(), b"original")


if __name__ == "__main__":
    unittest.main()

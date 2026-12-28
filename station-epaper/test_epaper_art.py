"""Native e-paper artwork, including fallback behavior in an offline Pi kit."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image, ImageDraw, ImageOps

from epaper_art import ART, archive_member, make_portrait, portrait


class EpaperArtTest(unittest.TestCase):
    def setUp(self):
        portrait.cache_clear()
        self.addCleanup(portrait.cache_clear)

    def test_white_paper_black_contour_and_ordered_shades(self):
        source = Image.new("RGBA", (104, 104), (255, 0, 0, 0))
        draw = ImageDraw.Draw(source)
        for i, tone in enumerate((0, 100, 180, 255)):
            draw.rectangle((8 + i * 22, 8, 29 + i * 22, 95), fill=(tone, tone, tone, 255))
        art = make_portrait(source)
        self.assertEqual((art.mode, art.size), ("1", (104, 104)))
        self.assertEqual(art, make_portrait(source.copy()))
        self.assertEqual(ImageOps.invert(art).getbbox(), (8, 8, 96, 96))
        self.assertIsNone(art.crop((95, 8, 96, 96)).getbbox())
        dark, mid, pale, light = [art.crop((13 + i * 22, 22, 25 + i * 22, 82)).histogram()[0]
                                  for i in range(4)]
        self.assertTrue(dark == 720 > mid > pale > light == 0)
        self.assertEqual(make_portrait(source, 68).size, (68, 68))

    def test_highlight_survives_in_a_dark_eye(self):
        with Image.open(ART / "web/bkcchi-256.png") as master:
            original = master.tobytes()
            art = make_portrait(master)
            self.assertEqual(master.tobytes(), original)
        # The chickadee's eye is set in an otherwise solid black cap.
        eye = art.crop((31, 20, 40, 29))
        self.assertTrue(0 < eye.histogram()[255] < 16)
        self.assertGreater(art.crop((43, 32, 65, 40)).histogram()[255], 150)

    def test_two_mark_fallback_matches_approved_pixels_without_external_artwork(self):
        with TemporaryDirectory() as root, patch("epaper_art.ART", Path(root)):
            icon = portrait("")
            self.assertEqual((icon.mode, icon.size), ("1", (104, 104)))
            self.assertEqual(sha256(icon.tobytes()).hexdigest(),
                             "4f1baf07e27c2cadc3520af38817c10c5897346230cd62b04943216def395644")

    def test_cached_packaged_asset_then_master_then_placeholder(self):
        with TemporaryDirectory() as root, patch("epaper_art.ART", Path(root)):
            packed = Path(root) / "epaper/norcar-104.png"
            color = Path(root) / "web/norcar-256.png"
            packed.parent.mkdir()
            color.parent.mkdir()
            prepared = Image.new("1", (104, 104), 255)
            prepared.putpixel((15, 15), 0)
            prepared.save(packed)
            with Image.open(ART / "web/norcar-256.png") as master:
                master.save(color)
                expected = make_portrait(master)
            self.assertEqual(portrait("norcar"), prepared)
            packed.write_bytes(b"incomplete")
            self.assertEqual(portrait("norcar"), prepared)
            portrait.cache_clear()
            self.assertEqual(portrait("norcar"), expected)
            color.unlink()
            portrait.cache_clear()
            fallback = portrait("norcar")
            self.assertEqual((fallback.mode, fallback.size), ("1", (104, 104)))
            self.assertEqual(fallback.getextrema(), (0, 255))
            self.assertNotEqual(fallback, expected)
            for code in ("unknownbird", "../norcar", "", None):
                self.assertEqual(portrait(code), fallback)

    def test_home_archive_serves_portraits_and_fonts_when_individual_assets_are_absent(self):
        with TemporaryDirectory() as tmp, patch("epaper_art.ART", Path(tmp)):
            path = Path(tmp) / "epaper.zip"
            name = "bkcchi-104.png"
            master = ART / "epaper-masters" / name
            with ZipFile(path, "w") as archive:
                archive.write(master, name)
                archive.writestr("Literata.ttf", b"font bytes")
            self.assertEqual(archive_member("Literata.ttf").read(), b"font bytes")
            self.assertIsNone(archive_member("missing"))
            with Image.open(master) as image:
                self.assertEqual(portrait("bkcchi").tobytes(), image.tobytes())
            native = Path(tmp) / "epaper" / name
            native.parent.mkdir()
            local = Image.new("1", (104, 104), 255)
            local.save(native)
            portrait.cache_clear()
            with Image.open(master) as image:
                self.assertEqual(portrait("bkcchi").tobytes(), image.tobytes())
            path.write_bytes(b"invalid zip")
            self.assertIsNone(archive_member(name))
            portrait.cache_clear()
            self.assertEqual(portrait("bkcchi"), local)

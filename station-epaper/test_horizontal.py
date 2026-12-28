"""Exercise both panel mountings, display content and hot switching."""
from io import BytesIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

from epaper_layout import LANDSCAPE, PORTRAIT
from screen_preview import FramePublisher, current_frame, display_path, horizontal_mode
from station import run


class HorizontalTest(unittest.TestCase):
    def test_same_pixel_bytes_with_different_dimensions_are_republished(self):
        with TemporaryDirectory() as tmp:
            output = FramePublisher(Path(tmp) / 'frame')
            for size in (PORTRAIT, LANDSCAPE, PORTRAIT):
                frame = Image.new('1', size, 255)
                output.present(frame)
                with Image.open(BytesIO(current_frame(output.path))) as image:
                    self.assertEqual(image.size, size)

    def test_saved_orientation_reloads_without_restart(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {'XDG_CONFIG_HOME': tmp}):
            path = display_path()
            path.parent.mkdir()
            for invalid in ('{', '[]', '{"horizontal":1}', '{"horizontal":"false"}'):
                path.write_text(invalid)
                self.assertFalse(horizontal_mode())
            path.write_text('{"horizontal":true}')
            now = 0
            frames = {}

            def present(frame, **options):
                frames[now] = frame.size if frame else None
                if now == 5:
                    path.write_text('{"horizontal":false}')
                if now == 6:
                    path.write_text('{"horizontal":true}')

            def advance(seconds):
                nonlocal now
                now += seconds
                if now > 7:
                    raise KeyboardInterrupt

            args = SimpleNamespace(database=Path(tmp) / 'db', clips=None, build=None, model_version='2.4')
            with patch('station.latest', return_value=None), \
                    patch('station.time.monotonic', side_effect=lambda: now), \
                    patch('station.time.sleep', side_effect=advance), self.assertRaises(KeyboardInterrupt):
                run(present, args, {}, lambda: None, lambda: True)
            self.assertEqual([frames[i] for i in (5, 6, 7)], [LANDSCAPE, PORTRAIT, LANDSCAPE])

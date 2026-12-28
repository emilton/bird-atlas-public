"""Exercise both panel mountings, display content and hot switching."""
from io import BytesIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image

import display
from display import HORIZONTAL, SIZE, Report, boot_animation, panel_buffer, phase_frame, startup
from screen_preview import FramePublisher, current_frame, display_path, horizontal_mode
from station import Panel, run
from wifi import WifiStatus


class HorizontalTest(unittest.TestCase):
    def test_native_rendering_preserves_both_mountings_and_boot_timing(self):
        for horizontal, size in ((False, SIZE), (True, HORIZONTAL)):
            cover = startup("abc1234", True, "2.4", horizontal=horizontal)
            frames = list(boot_animation(cover))
            self.assertEqual(sum(ms for _, ms in frames), 9000)
            self.assertEqual({im.size for im, _ in frames}, {size})
            self.assertEqual(frames[-1][0].tobytes(), cover.tobytes())
            native = panel_buffer(cover, 90)
            self.assertEqual(native.size, HORIZONTAL)
            self.assertEqual(panel_buffer(cover, 270).tobytes(),
                             native.transpose(Image.Transpose.ROTATE_180).tobytes())
            if horizontal:
                self.assertEqual(native.tobytes(), cover.tobytes())
                self.assertEqual(cover.crop((0, 0, 32, 32)).tobytes(), display.portrait('bkcchi').tobytes())
                self.assertEqual({im.crop((32, 0, 128, 32)).tobytes() for im, _ in frames},
                                 {cover.crop((32, 0, 128, 32)).tobytes()})

    def test_whole_portrait_and_plot_survive_long_or_pending_names(self):
        plot = Image.new('1', (32, 32))
        for i in range(32):
            plot.putpixel((i, i // 2), 255)
        for status in ({}, {'provisional': True}, {'rejected': True}):
            report = Report(1, 'Black-capped Chickadee', 'bkcchi', '07:26', **status)
            with patch('display.write', wraps=display.write) as writer:
                frame = phase_frame('bird', report, current_clock='08:00', feature_age=1,
                                    horizontal=True, spectrum=plot)
            self.assertEqual(frame.size, HORIZONTAL)
            self.assertEqual(frame.crop((2, 0, 34, 32)).tobytes(), display.portrait(report.code).tobytes())
            self.assertEqual(frame.crop((94, 0, 126, 32)).tobytes() == plot.tobytes(), not status)
            for left, right in ((0, 2), (34, 38), (39, 41), (87, 89), (90, 94), (126, 128)):
                self.assertIsNone(frame.crop((left, 0, right, 32)).getbbox())
            lines = [call.args[1] for call in writer.call_args_list]
            self.assertIn('Black-capped', lines)
            self.assertIn('Chickadee', lines)
            self.assertEqual('Checking' in lines, report.provisional)
            self.assertEqual('saved' in lines, report.rejected)
        self.assertGreater(len(display.name_pages('One Two Three Four Five Six Seven Eight Nine', display.TEXT_WIDTH)), 1)

    def test_wifi_and_status_fit_without_spilling_across_dividers(self):
        wifi = WifiStatus('client', dbm=-63, address='longstationname.local')
        for mode in ('listening', 'waiting'):
            def render(phase):
                return phase_frame(mode, current_clock='19:42', horizontal=True, wifi=wifi,
                                   phase=phase, live_feed=True, mic_waves=2)
            start, later = render(0), render(2)
            self.assertEqual(start.size, HORIZONTAL)
            self.assertEqual(start.crop((0, 0, 94, 32)).tobytes(), later.crop((0, 0, 94, 32)).tobytes())
            self.assertNotEqual(start.tobytes(), later.tobytes())
            for x in (38, 89):
                self.assertEqual(start.crop((x, 0, x + 1, 32)).getbbox(), (0, 3, 1, 29))
            self.assertIsNotNone(start.crop((94, 25, 126, 32)).getbbox())
        self.assertEqual(phase_frame('notice', current_clock='', horizontal=True).size, HORIZONTAL)
        self.assertIsNone(phase_frame('off', current_clock='', horizontal=True))

    def test_same_pixel_bytes_with_different_dimensions_are_republished(self):
        with TemporaryDirectory() as tmp:
            output = FramePublisher(Path(tmp) / 'frame')
            panel = Panel(Mock(), 90)
            for size in (SIZE, HORIZONTAL, SIZE):
                frame = Image.new('1', size, 255)
                output.present(frame)
                panel.present(frame)
                with Image.open(BytesIO(current_frame(output.path))) as image:
                    self.assertEqual(image.size, size)
            self.assertEqual(panel.screen.show.call_count, 3)

    def test_saved_orientation_reloads_without_restart_or_waking_sleep(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {'XDG_CONFIG_HOME': tmp}):
            path = display_path()
            path.parent.mkdir()
            for invalid in ('{', '[]', '{"horizontal":1}', '{"horizontal":"false"}'):
                path.write_text(invalid)
                self.assertFalse(horizontal_mode())
            path.write_text('{"horizontal":true}')
            now = 0
            frames = {}
            def present(frame):
                frames[now] = frame.size if frame else None
                if now in (0, 21):
                    path.write_text('{"horizontal":false}')
                if now == 6:
                    path.write_text('{"horizontal":true}')
            def advance(seconds):
                nonlocal now
                now += seconds
                if now > 30:
                    raise KeyboardInterrupt
            args = SimpleNamespace(database=Path(tmp) / 'db', clips=None, build=None, model_version='2.4')
            with patch('station.latest', return_value=None), patch('station.boot_animation', return_value=[]), \
                    patch('station.time.monotonic', side_effect=lambda: now), \
                    patch('station.time.time', side_effect=lambda: now + 30), \
                    patch('station.time.sleep', side_effect=advance), self.assertRaises(KeyboardInterrupt):
                run(present, args, {}, lambda: None, lambda: True)
            self.assertEqual([frames[i] for i in (0, 1, 7, 20, 22, 30)],
                             [HORIZONTAL, SIZE, HORIZONTAL, None, None, SIZE])

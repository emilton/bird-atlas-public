"""Exercise the Zero 2 W SPI path without opening any devices."""
from datetime import date
from dataclasses import replace
import json
from pathlib import Path
import sys
import time
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

from PIL import Image

from display import Report
import epaper
import station
from epaper_layout import render
from wifi import WifiStatus


class EpaperTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = 1000
        self.spi = Mock()
        self.chip = MagicMock()
        self.chip.__enter__.return_value = self.chip
        self.lines = self.chip.request_lines.return_value.__enter__.return_value
        self.chip.get_line_info.side_effect = lambda pin: SimpleNamespace(
            name=f"GPIO{pin}", used=False, direction="in")
        line = SimpleNamespace(Direction=SimpleNamespace(INPUT="in", OUTPUT="out"),
                               Value=SimpleNamespace(ACTIVE=1, INACTIVE=0))
        gpiod = SimpleNamespace(Chip=Mock(return_value=self.chip), line=line,
                                LineSettings=SimpleNamespace)
        drivers = {"gpiod": gpiod, "gpiod.line": line,
                   "spidev": SimpleNamespace(SpiDev=Mock(return_value=self.spi))}
        for handle in [patch.dict("sys.modules", drivers), patch("epaper.os.access", return_value=True),
                       patch("epaper.frame_path", return_value=Path(tmp.name) / "screen"),
                       patch("epaper.time.localtime", side_effect=lambda: time.gmtime(self.now - 1000 + 9 * 3600)),
                       patch("epaper.time.monotonic", side_effect=lambda: self.now),
                       patch("epaper.time.sleep", side_effect=self.advance)]:
            handle.start()
            self.addCleanup(handle.stop)

    def advance(self, seconds):
        self.now += seconds

    def test_clockwise_ram_like_beak_on_including_last_six_white_bits(self):
        for size, angle, pos in [((250, 122), 90, 15), ((250, 122), 270, 249 * 16),
                                 ((122, 250), 90, 0), ((122, 250), 270, 3999)]:
            frame = Image.new("1", size, 255)
            frame.putpixel((0, 0), 0)
            expected = bytearray([255] * 4000)
            expected[pos] = 0xbf if pos % 16 == 15 else 0x7f
            self.assertEqual(epaper.panel_bytes(frame, angle), expected)
        black = Image.new("1", (122, 250), 0)
        self.assertEqual(epaper.panel_bytes(black, 90), (bytes(15) + b"\x3f") * 250)
        with self.assertRaises(ValueError):
            epaper.panel_bytes(Image.new("1", (128, 32)), 90)

    def test_refuses_existing_led_drive_or_claim_before_opening_spi(self):
        for used, direction in [(False, "out"), (True, "in")]:
            self.chip.get_line_info.side_effect = None
            self.chip.get_line_info.return_value = SimpleNamespace(name="GPIO24", used=used,
                                                                   direction=direction)
            with self.assertRaisesRegex(RuntimeError, "GPIO24"), epaper.hardware_panel(90):
                self.fail("unsafe configuration accepted")
        self.chip.request_lines.assert_not_called()
        self.spi.open.assert_not_called()

    def test_missing_spi_does_not_toggle_gpio(self):
        with patch("epaper.os.access", return_value=False), self.assertRaisesRegex(RuntimeError, "SPI0"):
            with epaper.hardware_panel(90):
                self.fail("SPI unavailable")
        self.chip.request_lines.assert_not_called()

    def test_only_physical_driver_opens_spi(self):
        for driver in ("virtual", "epd2in13-v4"):
            with patch.object(sys, "argv", ["station.py", "--driver", driver, "--database", "/nonexistent/db"]), \
                    patch("station.watch_wifi", return_value=MagicMock()), \
                    patch("station.species_index", return_value={}), \
                    patch("station.frame_path", epaper.frame_path), patch("epaper.render_station") as run:
                station.main()
            run.assert_called_once()
            if driver == "virtual":
                self.spi.open.assert_not_called()
            else:
                self.spi.open.assert_called_once_with(0, 0)

    def test_replay_uses_heard_time_and_partial_changes_across_hour_boundary(self):
        first = Report(1, "Blue Jay", "blujay", "10:34")
        second = replace(first, id=2, clock="10:38")
        tile = Image.new("1", (112, 48), 255)
        a, b = [epaper.render_replay(r, tile) for r in (first, second)]
        with epaper.hardware_panel(270) as panel, patch.object(panel, "refresh") as refresh:
            panel.present(render())
            self.assertEqual(panel.present(a, page="replay", detection=1), a)
            self.advance(3600)
            self.assertEqual(panel.present(a, page="replay", detection=1), a)
            self.assertEqual(panel.present(b, page="replay", detection=2), b)
            self.assertEqual(panel.present(render()), render(updated="10:00"))
            self.assertEqual([c.kwargs["partial"] for c in refresh.call_args_list],
                             [False, False, True, False])

    def test_startup_keeps_the_build_footer_until_ready_then_uses_partial(self):
        wifi = WifiStatus("client", address="cedar.local")
        cover = epaper.startup_frame("2.4", wifi.address, date(2026, 12, 21))
        sources = Mock(available=True, live=False)
        sources.update.side_effect = [None] * 30 + [KeyboardInterrupt]
        sources.wait.side_effect = self.advance
        with epaper.hardware_panel(270) as panel, patch.object(panel, "refresh") as refresh, \
                patch("epaper.horizontal_mode", return_value=False), self.assertRaises(KeyboardInterrupt):
            epaper.render_station(panel.present, lambda: wifi, sources, cover=cover)
        self.assertEqual([c.args[0] for c in refresh.call_args_list],
                         [cover, render(wifi=wifi, updated="09:00")])
        self.assertEqual([c.kwargs["partial"] for c in refresh.call_args_list], [False, True])
        self.assertEqual(panel.updated, 1005)
        self.assertEqual(panel.page, "normal")

    def test_delayed_recorder_shows_waiting_then_clears_promptly(self):
        cover = epaper.boot_frame(None, "2.4")
        sources = Mock(available=False, live=False)
        sources.wait.side_effect = self.advance
        def update(now):
            if now > 1125:
                raise KeyboardInterrupt
            sources.available = now >= 1120
        sources.update.side_effect = update
        with epaper.hardware_panel(270) as panel, patch.object(panel, "refresh") as refresh, \
                patch("epaper.horizontal_mode", return_value=False), self.assertRaises(KeyboardInterrupt):
            epaper.render_station(panel.present, lambda: None, sources, cover=cover)
        self.assertEqual([c.args[0] for c in refresh.call_args_list], [
            cover, render(waiting=True, updated="09:01"), render(updated="09:02")])
        self.assertEqual([c.kwargs["partial"] for c in refresh.call_args_list], [False, True, True])

    def test_date_is_for_the_installed_platform_not_the_clock_or_a_stale_stamp(self):
        with TemporaryDirectory() as directory, patch("epaper.station_address", return_value="cedar.local"), \
                patch("epaper.horizontal_mode", return_value=False):
            root = Path(directory)
            path = root / "build.json"
            platform = root / "platform-build.json"
            stamp = root / "platform-date.json"
            def expected(day=None):
                return epaper.startup_frame("2.4", "cedar.local", day)
            self.assertEqual(epaper.boot_frame(path, "2.4"), expected())
            source = {"commit": "2185590c83", "dirty": True}
            path.write_text(json.dumps({"source": source}))
            platform.write_text(json.dumps({"id": "installed"}))
            self.assertEqual(epaper.boot_frame(path, "2.4"), expected())
            for invalid in ("{", "null", "[]", '{"id":"different","date":"2025-09-01"}',
                            '{"id":"installed","date":"2026-02-30"}', '{"id":"installed","date":42}'):
                stamp.write_text(invalid)
                self.assertEqual(epaper.boot_frame(path, "2.4"), expected())
            stamp.write_text(json.dumps({"id": "installed", "date": "2026-12-21"}))
            self.assertEqual(epaper.boot_frame(path, "2.4"), expected(day=date(2026, 12, 21)))
            source["dirty"] = False
            path.write_text(json.dumps({"build": {"source": source}}))
            self.assertEqual(epaper.boot_frame(path, "2.4"), expected(date(2026, 12, 21)))

    def test_pins_full_update_and_sleep(self):
        # Ready at startup and after reset and init, high during the full update.
        self.lines.get_value.side_effect = [0, 0, 0, 1] + [1] * 50 + [0, 0]
        frame = render()
        with epaper.hardware_panel(90) as panel:
            frame = panel.present(frame)
            self.assertEqual(frame, render(updated="09:00"))
            config = self.chip.request_lines.call_args.kwargs["config"]
            self.assertEqual(set(config), {24, 17, 25})
            self.assertEqual([config[pin].direction for pin in (24, 17, 25)], ["in", "out", "out"])
            self.assertEqual((config[17].output_value, config[25].output_value), (1, 0))
            self.spi.open.assert_called_once_with(0, 0)
            self.assertEqual((self.spi.mode, self.spi.max_speed_hz), (0, 2_000_000))
            self.assertEqual([c.args[0][0] for c in self.spi.writebytes.call_args_list],
                             [0x12, 1, 0x11, 0x44, 0x45, 0x4e, 0x4f, 0x3c, 0x21, 0x18,
                              0x24, 0x4e, 0x4f, 0x26, 0x22, 0x20])
            self.assertEqual([c.args[0] for c in self.spi.writebytes2.call_args_list][-5:],
                             [epaper.panel_bytes(frame, 90), bytes(1), bytes(2),
                              epaper.panel_bytes(frame, 90), b"\xf7"])
            self.assertTrue(all(c.args[0] == 24 for c in self.lines.get_value.call_args_list))
            self.assertEqual({c.args[0] for c in self.lines.set_value.call_args_list}, {17, 25})
            # Check inside the context. The daemon stays alive between refreshes.
            states = dict(c.args for c in self.lines.set_value.call_args_list)
            self.assertEqual(states, {17: 1, 25: 0})
        self.spi.close.assert_called_once()
        self.lines.set_value.assert_called_with(17, 1)

    def test_stuck_low_stuck_high_and_short_pulse_never_publish(self):
        for values in [lambda pin: 0, lambda pin: 1, [0, 0, 0, 1, 0]]:
            self.advance(200)
            start = self.now
            self.spi.reset_mock()
            self.lines.get_value.side_effect = values
            with epaper.hardware_panel(90) as panel:
                with self.assertRaisesRegex((TimeoutError, RuntimeError), "BUSY"):
                    panel.present(render())
                self.assertIsNone(panel.current)
                if any(c.args[0] == [0x20] for c in self.spi.writebytes.call_args_list):
                    self.assertGreaterEqual(self.now - start, epaper.REFRESH_TIMEOUT)

    def test_restart_waits_for_an_in_flight_refresh_before_resetting(self):
        epaper.frame_path().with_name("epaper-refresh").write_text(str(self.now))
        self.lines.get_value.side_effect = lambda pin: 1
        with epaper.hardware_panel(90) as panel:
            with self.assertRaisesRegex(TimeoutError, "BUSY"):
                panel.present(render())
            self.lines.set_value.assert_not_called()
            self.spi.writebytes.assert_not_called()
            self.assertIsNone(panel.current)

    def test_immediate_sighting_and_plot_wait_only_for_hardware(self):
        full = [0, 0, 0, 1] + [1] * 50 + [0, 0]
        partial = [0, 1] + [1] * 35 + [0, 0]
        # The new writes arrive while BUSY is briefly high. No software clock
        # advances here apart from controller timing and the BUSY polls.
        busy = [1] * 12 + [0]
        self.lines.get_value.side_effect = full + busy + full + busy + partial + busy + full
        bird = Report(2, "Blue Jay", "blujay", "09:00")
        tile = Image.new("1", (112, 48), 255)
        with epaper.hardware_panel(270) as panel:
            panel.present(render())
            panel.present(render(bird), page="bird", detection=2)
            panel.present(render(bird, spectrum=tile), page="bird", detection=2)
            panel.present(render())
        commands = [c.args[0][0] for c in self.spi.writebytes.call_args_list]
        self.assertEqual(commands.count(0x20), 4)
        self.assertEqual(commands.count(0x12), 3)
        self.assertEqual(sum(c.args[0] == b"\xff" for c in self.spi.writebytes2.call_args_list), 1)
        self.assertLess(self.now - 1000, 3)

    def test_rotation_is_full_and_immediate_and_identical_frames_are_skipped(self):
        original, latest = render(), render(horizontal=True)
        with epaper.hardware_panel(90) as panel, patch.object(panel, "refresh") as refresh:
            first = panel.present(original)
            self.assertEqual(first, render(updated="09:00"))
            self.assertIs(panel.present(None), first)
            self.assertIs(panel.present(original.copy()), first)
            self.assertEqual(panel.present(latest), render(horizontal=True, updated="09:00"))
            panel.rotation = 270
            panel.present(latest)
            self.assertEqual([c.kwargs["partial"] for c in refresh.call_args_list], [False] * 3)

    def test_first_listening_update_of_each_hour_is_full_even_after_midnight(self):
        body = render()
        self.now += 23 * 60 * 60 + 59 * 60 - 9 * 60 * 60
        with epaper.hardware_panel(270) as panel, patch.object(panel, "refresh") as refresh:
            self.assertEqual(panel.present(body), render(updated="23:59"))
            self.advance(59)
            panel.present(body)
            self.assertEqual(refresh.call_count, 1)
            self.advance(1)
            for minute in range(0, 60, 5):
                self.assertEqual(panel.present(body), render(updated=f"00:{minute:02d}"))
                self.advance(300)
            # A late poll must not miss the full refresh for 01:00.
            self.advance(72)
            self.assertEqual(panel.present(body), render(updated="01:01"))
            self.assertEqual([c.kwargs["partial"] for c in refresh.call_args_list],
                             [False, False] + [True] * 11 + [False])

    def test_local_update_sends_only_changed_bytes_and_syncs_both_banks(self):
        for angle in (90, 270):
            for horizontal in (False, True):
                self.advance(300)
                self.lines.get_value.side_effect = [0, 0, 0, 1] + [1] * 50 + [0, 0]
                with epaper.hardware_panel(angle) as panel:
                    body = render(Report(2, "Blue Jay", "blujay", "08:41"), horizontal=horizontal)
                    before = epaper.panel_bytes(panel.present(body), angle)
                    self.spi.reset_mock()
                    self.lines.get_value.side_effect = [0, 1] + [1] * 35 + [0, 0]
                    self.advance(300)
                    after = epaper.panel_bytes(panel.present(body), angle)
                    self.assertNotEqual(before, after)
                    commands = [c.args[0][0] for c in self.spi.writebytes.call_args_list]
                    self.assertEqual(commands, [0x3c, 1, 0x11, 0x44, 0x45, 0x4e, 0x4f, 0x24,
                                                0x22, 0x20, 0x4e, 0x4f, 0x26, 0x4e, 0x4f, 0x24])
                    data = [c.args[0] for c in self.spi.writebytes2.call_args_list]
                    self.assertEqual((data[0], data[8]), (b"\x80", b"\xff"))
                    x, right = data[3]
                    y, high, bottom, end_high = data[4]
                    self.assertEqual((high, end_high), (0, 0))
                    self.assertEqual(data[5:7], [bytes([x]), bytes([y, 0])])
                    self.assertEqual(data[9:], data[5:8] * 2)
                    width = right - x + 1
                    self.assertEqual(len(data[7]), width * (bottom - y + 1))
                    # Proportional digits may recenter the entire clock. Require the
                    # tightest byte-aligned rectangle, including in rotated RAM.
                    changed = [divmod(i, 16) for i, (a, b) in enumerate(zip(before, after)) if a != b]
                    rows, columns = zip(*changed)
                    self.assertEqual((x, y, right, bottom),
                                     (min(columns), min(rows), max(columns), max(rows)))
                    self.assertLessEqual(len(data[7]), 3 * 56 if horizontal else 8 * 16)
                    restored = bytearray(before)
                    for row in range(y, bottom + 1):
                        offset = (row - y) * width
                        restored[16 * row + x:16 * row + right + 1] = data[7][offset:offset + width]
                    self.assertEqual(restored, after)
                    self.assertEqual(dict(c.args for c in self.lines.set_value.call_args_list),
                                     {17: 1, 25: 0})

    def test_partial_busy_failure_does_not_advance_preview_or_reuse_base(self):
        with epaper.hardware_panel(90) as panel:
            body = render()
            with patch.object(panel, "refresh"):
                first = panel.present(body)
            self.advance(300)
            self.lines.get_value.side_effect = lambda pin: 0
            with self.assertRaisesRegex(TimeoutError, "BUSY"):
                panel.present(body)
            self.assertIs(panel.current, first)
            with patch.object(panel, "refresh") as refresh:
                panel.present(body)
                self.assertFalse(refresh.call_args.kwargs["partial"])
            with epaper.hardware_panel(90) as restarted, patch.object(restarted, "refresh") as refresh:
                self.assertEqual(restarted.present(body), render(updated="09:05"))
                self.assertFalse(refresh.call_args.kwargs["partial"])

    def test_scientific_name_gets_ten_visible_seconds_including_time_before_confirmation(self):
        jay = Report(7, "Blue Jay", "blujay", "09:00", scientific_name="Cyanocitta cristata")
        pending = replace(jay, id=-1, saved=False)
        tile = Image.new("1", (112, 48))
        for horizontal in (False, True):
            for tentative in (False, True):
                self.now = 1000
                confirmed_at = 1005.625 if tentative else 1000
                recorder = SimpleNamespace(plot=Mock())
                recorder.plot.update.return_value = tile
                sources = Mock(available=True, live=False)
                sources.wait.side_effect = self.advance
                frames = []

                def update(now):
                    if now > confirmed_at + 301:
                        raise KeyboardInterrupt
                    recorder.appeared = 1000 if now < confirmed_at else confirmed_at
                    if now < confirmed_at:
                        recorder.report = pending
                    elif tentative and now < 1008:
                        recorder.report = jay
                    else:
                        recorder.report = replace(jay, clip="jay.wav")
                    return recorder

                def refresh(frame, partial):
                    frames.append((self.now, frame, partial))
                    if len(frames) == 1:
                        self.advance(2.625)

                sources.update.side_effect = update
                with epaper.hardware_panel(270) as panel, patch.object(panel, "refresh", refresh), \
                        patch("epaper.horizontal_mode", return_value=horizontal), self.assertRaises(KeyboardInterrupt):
                    epaper.render_station(panel.present, lambda: None, sources)
                name = render(jay, horizontal=horizontal, updated="09:00")
                call = render(jay, spectrum=tile, horizontal=horizontal, updated="09:00")
                self.assertEqual(frames[:2], [(1000, name, False), (1012.625, call, True)])
                self.assertEqual(frames[-1][1:], (render(horizontal=horizontal, updated="09:05"), False))
                self.assertEqual(frames[-1][0] - confirmed_at, 300 if tentative else 300.625)
                self.assertEqual(recorder.plot.update.call_count, 1)

    def test_new_sighting_replaces_name_or_plot_immediately_and_gets_its_own_dwell(self):
        jay = Report(7, "Blue Jay", "blujay", "09:00", "jay.wav", scientific_name="Cyanocitta cristata")
        next_jay = replace(jay, id=8, clip="next.wav")
        crow = Report(9, "American Crow", "amecro", "09:00", "crow.wav", scientific_name="Corvus brachyrhynchos")
        tile = Image.new("1", (112, 48))
        recorder = SimpleNamespace(plot=Mock())
        recorder.plot.update.return_value = tile
        sources = Mock(available=True, live=False)
        sources.wait.side_effect = self.advance
        samples = {}

        def update(now):
            if now == 1030:
                raise KeyboardInterrupt
            if now in (1000, 1005, 1016):
                recorder.appeared = now
                recorder.report = {1000: jay, 1005: next_jay, 1016: crow}[now]
            return recorder

        sources.update.side_effect = update
        with patch("epaper.horizontal_mode", return_value=False), self.assertRaises(KeyboardInterrupt):
            epaper.render_station(lambda body, **kw: samples.update({self.now: body}), lambda: None, sources)
        for now, frame in samples.items():
            bird = jay if now < 1016 else crow
            self.assertEqual(frame, render(bird, spectrum=tile if now == 1015 or now >= 1026 else None))

    def test_full_width_spectrogram_comes_from_the_saved_clip_once(self):
        bird = Report(7, "Blue Jay", "blujay", "09:00", clip="jay.wav")
        tile = Image.new("1", (112, 48))
        tile.putpixel((100, 44), 255)
        recorder = SimpleNamespace(report=bird, appeared=self.now, plot=Mock())
        recorder.plot.update.side_effect = [None, tile]
        sources = Mock(available=True, live=False)
        sources.update.side_effect = [recorder] * 10 + [KeyboardInterrupt]
        sources.wait.side_effect = self.advance
        present = Mock()
        with patch("epaper.horizontal_mode", return_value=False), self.assertRaises(KeyboardInterrupt):
            epaper.render_station(present, lambda: None, sources)
        recorder.plot.update.assert_called_with(bird, size=(112, 48))
        self.assertEqual(recorder.plot.update.call_count, 2)
        present.assert_called_with(render(bird, spectrum=tile), page="bird",
                                   detection=(recorder, bird.id, recorder.appeared))

    def test_continuous_new_wavs_cannot_starve_display_or_web_preview(self):
        sources = Mock(available=True, live=False)
        recorder = SimpleNamespace(plot=Mock())
        recorder.plot.update.return_value = None
        frames = []

        def update(now):
            if now >= 1030:
                raise KeyboardInterrupt
            recorder.report = Report(now, "Blue Jay", "blujay", "09:00", f"{now}.wav")
            recorder.appeared = now
            return recorder

        def present(body, *, detection=None, **kwargs):
            frames.append(detection[1] if body else None)

        sources.update.side_effect = update
        sources.wait.side_effect = self.advance
        with patch("epaper.horizontal_mode", return_value=False), self.assertRaises(KeyboardInterrupt):
            epaper.render_station(present, lambda: None, sources)
        self.assertEqual(len(frames), 30)
        self.assertEqual(frames[1::2], list(range(1001, 1030, 2)))

    def test_next_save_is_partial_then_full_return_after_five_minutes(self):
        wifi = WifiStatus("client", address="cedar.local")
        sources = Mock(available=True, live=False)
        recorder = SimpleNamespace(report=None, plot=Mock())
        first = Report(1, "Northern Cardinal", "norcar", "09:00")
        second = Report(2, "Blue Jay", "blujay", "09:02")
        changes = {1006: first, 1120: second}
        frames = []

        def update(now):
            if now >= 1421:
                raise KeyboardInterrupt
            if now in changes:
                recorder.report, recorder.appeared = changes[now], now
            return recorder if recorder.report else None

        def refresh(frame, partial):
            frames.append((self.now, frame, partial))

        sources.update.side_effect = update
        sources.wait.side_effect = self.advance
        with epaper.hardware_panel(90) as panel, patch.object(panel, "refresh", refresh), \
                patch("epaper.horizontal_mode", return_value=False), patch("epaper.render", wraps=render) as draw, \
                self.assertRaises(KeyboardInterrupt):
            epaper.render_station(panel.present, lambda: wifi, sources)
        self.assertEqual(draw.call_count, 4)
        self.assertEqual(frames, [
            (1005, render(wifi=wifi, updated="09:00"), False),
            (1006, render(first, updated="09:00"), False),
            (1120, render(second, updated="09:02"), True),
            (1300, render(second, updated="09:05"), True),
            (1420, render(wifi=wifi, updated="09:07"), False),
        ])

    def test_checking_birds_get_full_entry_and_clear_after_the_latest_one(self):
        goldfinch = Report(-1, "American Goldfinch", "amegfi", "09:00", saved=False)
        crow = Report(-2, "American Crow", "amecro", "09:00", saved=False)
        sources = Mock(available=True, live=False)
        recorder = SimpleNamespace(report=None, plot=Mock())
        arrivals = {1006: goldfinch, 1012: crow}
        frames = []

        def update(now):
            if now > 1043:
                raise KeyboardInterrupt
            if now in arrivals:
                recorder.report, recorder.appeared = arrivals[now], now
            return recorder if recorder.report else None

        sources.update.side_effect = update
        sources.wait.side_effect = self.advance
        with epaper.hardware_panel(270) as panel, patch.object(panel, "refresh", side_effect=lambda frame, partial:
                frames.append((self.now, frame, partial))), patch("epaper.horizontal_mode", return_value=False), \
                self.assertRaises(KeyboardInterrupt):
            epaper.render_station(panel.present, lambda: None, sources)
        recorder.plot.update.assert_not_called()
        self.assertEqual(frames, [
            (1005, render(updated="09:00"), False),
            (1006, render(goldfinch, updated="09:00"), False),
            (1012, render(crow, updated="09:00"), True),
            (1042, render(updated="09:00"), False),
        ])

    def test_checking_transitions_directly_to_call_even_if_path_is_late(self):
        checking = Report(-1, "Blue Jay", "blujay", "09:00", saved=False)
        confirmed = Report(1, "Blue Jay", "blujay", "09:00")
        clip = Report(1, "Blue Jay", "blujay", "09:00", clip="jay.wav")
        tile = Image.new("1", (112, 48), 255)
        recorder = SimpleNamespace(plot=Mock())
        recorder.plot.update.side_effect = [None, tile]
        sources = Mock(available=True, live=False)
        sources.wait.side_effect = self.advance

        def update(now):
            if now >= 1005:
                raise KeyboardInterrupt
            recorder.appeared = min(now, 1001)
            recorder.report = {1000: checking, 1001: confirmed}.get(now, clip)
            return recorder

        sources.update.side_effect = update
        with epaper.hardware_panel(270) as panel, patch.object(panel, "refresh") as refresh, \
                patch("epaper.horizontal_mode", return_value=False), self.assertRaises(KeyboardInterrupt):
            epaper.render_station(panel.present, lambda: None, sources)
        self.assertEqual([call.args[0] for call in refresh.call_args_list],
                         [render(checking, updated="09:00"), render(clip, spectrum=tile, updated="09:00")])
        self.assertEqual([call.kwargs["partial"] for call in refresh.call_args_list], [False, True])

    def test_missing_audio_ends_checking_without_hiding_the_bird(self):
        checking = Report(-1, "Blue Jay", "blujay", "09:00", saved=False)
        confirmed = Report(1, "Blue Jay", "blujay", "09:00")
        recorder = SimpleNamespace(plot=Mock())
        sources = Mock(available=True, live=False)
        sources.wait.side_effect = self.advance

        def update(now):
            if now >= 1005:
                raise KeyboardInterrupt
            recorder.appeared = min(now, 1001)
            recorder.report = checking if now == 1000 else confirmed
            return recorder

        sources.update.side_effect = update
        frames = []
        with patch("epaper.horizontal_mode", return_value=False), self.assertRaises(KeyboardInterrupt):
            epaper.render_station(lambda frame, **kw: frames.append(frame), lambda: None, sources)
        self.assertEqual(frames, [render(checking), None, None, render(confirmed), render(confirmed)])

    def test_late_plot_after_missing_audio_needs_no_extra_full_refresh(self):
        bird = Report(2, "Blue Jay", "blujay", "09:00")
        tile = Image.new("1", (112, 48), 255)
        with epaper.hardware_panel(270) as panel, patch.object(panel, "refresh") as refresh:
            panel.present(render())
            panel.present(render(Report(-1, "Blue Jay", "blujay", "09:00", saved=False)),
                          page="checking", detection=-1)
            panel.present(render(bird), page="bird", detection=2)
            # Confirmation alone changes the privacy state without refreshing the glass.
            self.assertEqual(panel.page, "bird")
            self.assertEqual(refresh.call_count, 2)
            self.assertEqual(panel.current, render(bird, updated="09:00"))
            plotted = render(bird, spectrum=tile)
            panel.present(plotted, page="bird", detection=2)
            self.assertEqual(panel.current, render(bird, spectrum=tile, updated="09:00"))
            panel.present(render(waiting=True), page="waiting")
            self.assertEqual([c.kwargs["partial"] for c in refresh.call_args_list],
                             [False, False, True, False])
            self.assertEqual(self.now, 1000)

    def test_hourly_full_update_never_interrupts_a_sighting(self):
        bird = render(Report(2, "Blue Jay", "blujay", "09:59"))
        self.advance(3599)
        with epaper.hardware_panel(270) as panel, patch.object(panel, "refresh") as refresh:
            panel.present(bird, page="bird", detection=2)
            self.advance(1)
            panel.present(bird, page="bird", detection=2)
            panel.present(render())
            panel.present(render(live_feed=True))
            self.assertEqual([c.kwargs["partial"] for c in refresh.call_args_list],
                             [False, True, False, True])

    def test_bird_after_clock_tick_is_full_and_late_clip_is_local(self):
        bird = Report(2, "Blue Jay", "blujay", "09:05")
        tile = Image.new("1", (112, 48), 255)
        with epaper.hardware_panel(270) as panel, patch.object(panel, "refresh") as refresh:
            panel.present(render())
            self.advance(300)
            panel.present(render())
            self.advance(1)
            panel.present(render(bird), page="bird", detection=2)
            self.assertEqual(panel.current, render(bird, updated="09:05"))
            self.advance(1)
            plotted = render(bird, spectrum=tile)
            panel.present(plotted, page="bird", detection=2)
            self.assertEqual([c.kwargs["partial"] for c in refresh.call_args_list], [False, True, False, True])

    def test_identical_saves_update_identity_without_duplicate_refresh(self):
        bird = render(Report(12, "Blue Jay", "blujay", "09:00"))
        with epaper.hardware_panel(270) as panel, patch.object(panel, "refresh") as refresh:
            first = panel.present(bird, page="bird", detection=12)
            self.advance(15)
            self.assertIs(panel.present(bird, page="bird", detection=13), first)
            self.assertEqual(panel.detection, 13)
            self.assertEqual(refresh.call_count, 1)

    def test_rapid_saves_show_every_new_bird_and_clear_immediately(self):
        with epaper.hardware_panel(270) as panel, patch.object(panel, "refresh") as refresh:
            panel.present(render())
            for i in range(1, 9):
                self.advance(1)
                body = render(Report(i, f"Bird {i}", "", "09:00"))
                panel.present(body, page="bird", detection=i)
                self.assertEqual(panel.detection, i)
            panel.present(render())
            self.assertEqual([c.kwargs["partial"] for c in refresh.call_args_list],
                             [False, False] + [True] * 7 + [False])

    def test_virtual_preview_keeps_cover_until_ready_and_updates_on_five_minutes(self):
        panel = epaper.VirtualPanel()
        cover = epaper.boot_frame(None, "2.4")
        panel.present(cover, page="startup")
        self.assertEqual(panel.present(None), cover)
        self.assertEqual(panel.present(render()), render(updated="09:00"))
        self.advance(299)
        self.assertEqual(panel.present(render()), render(updated="09:00"))
        self.advance(1)
        self.assertEqual(panel.present(render()), render(updated="09:05"))


if __name__ == "__main__":
    unittest.main()

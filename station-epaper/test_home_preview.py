"""The home display follows recorder changes without opening a microphone."""
from contextlib import closing, ExitStack
from io import BytesIO
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from display import Report
from station import DisplaySources, display_sources

USB = "1234567890abcdef"
NAMES = {"Cyanocitta cristata": ("Blue Jay", "blujay")}


def bird(row, stamp, clip=""):
    return Report(row, "Blue Jay", "blujay", "08:00", clip,
                  scientific_name="Cyanocitta cristata", detected_at=stamp)


class HomePreviewTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.args = SimpleNamespace(database=Path("/data/observations.db"), clips=Path("/data/clips"),
                                    display_sources=Path("/microphones"), build=None, model_version="2.4")
        self.usb = self.args.display_sources / USB / "data/observations.db"

    def test_private_snapshot_filters_invalid_paths_and_ports_and_fails_closed(self):
        with patch("socket.socket") as factory:
            sock = factory.return_value.__enter__.return_value
            workers = {USB: 32100, "../outside": 8080, "a"*16: False, "b"*16: 65536, "primary": "8080"}
            body = json.dumps({"workers": workers, "live": True}).encode()
            sock.makefile.return_value = BytesIO(b"HTTP/1.0 200 OK\r\n\r\n" + body)
            self.assertEqual(display_sources(self.args.display_sources), ({USB: 32100}, True))
            sock.connect.assert_called_once_with("/microphones/control.sock")
            sock.sendall.assert_called_once_with(b"GET /display-sources HTTP/1.0\r\n\r\n")
            for response in (b"", b"HTTP/1.0 503 Busy\r\n\r\n", b"HTTP/1.0 200 OK\r\n\r\n{}"):
                sock.makefile.return_value = BytesIO(response)
                self.assertEqual(display_sources(self.args.display_sources), ({}, False))
            sock.connect.side_effect = FileNotFoundError
            self.assertEqual(display_sources(self.args.display_sources), ({}, False))

    def simulate(self):
        self.rows = {self.usb: bird(1, 80), self.args.database: bird(500, 90)}
        self.workers = {USB: 32100}
        self.live = False
        self.stack.enter_context(patch("station.display_sources", side_effect=lambda root: (self.workers, self.live)))
        self.health = self.stack.enter_context(patch("station.audio_receiving", return_value=True))
        self.latest = self.stack.enter_context(patch("station.latest", side_effect=lambda db, names: self.rows[db]))
        self.fixed = Mock(side_effect=AssertionError("home preview probed the fixed recorder"))

    def sources(self):
        return self.stack.enter_context(closing(
            DisplaySources(self.args, NAMES, Mock(), self.fixed, self.fixed)))

    def test_reconnect_switch_and_pause_drop_stale_saves_and_history(self):
        self.simulate()
        sources = self.sources()
        self.assertIsNone(sources.update(0))
        self.health.assert_called_once_with("http://127.0.0.1:32100/api/v2/health/audio")
        self.assertTrue(all(c.args[0] == self.usb for c in self.latest.call_args_list))
        self.rows[self.usb] = bird(2, 100, "bird.wav")
        self.assertEqual(sources.update(1).plot.directory, self.usb.parent / "clips")
        for self.workers, port in [({USB: 43210}, 43210), ({"primary": 8080}, 8080)]:
            self.assertIsNone(sources.update(2))
            self.health.assert_called_with(f"http://127.0.0.1:{port}/api/v2/health/audio")
        self.rows[self.args.database] = bird(501, 104, "bird.wav")
        self.assertEqual(sources.update(3).plot.directory, self.args.clips)
        self.workers = {}
        self.assertIsNone(sources.update(4))
        self.assertFalse(sources.recorders)

    def test_multiple_recorders_use_time_and_keep_saved_birds_and_clips_separate(self):
        self.simulate()
        self.workers["primary"] = 8080
        sources = self.sources()
        self.rows[self.usb] = bird(2, 100, "usb.wav")
        self.rows[self.args.database] = bird(501, 99, "camera.wav")
        self.assertEqual(sources.update(0).report.clip, "usb.wav")
        self.rows[self.args.database] = bird(502, 104, "overlap.wav")
        self.assertEqual(sources.update(6).report.clip, "overlap.wav")
        self.rows[self.usb] = bird(3, 105)
        self.assertEqual(sources.update(7).report.id, 3)
        self.rows[self.usb] = bird(3, 105, "late.wav")
        selected = sources.update(8)
        self.assertEqual((selected.report.clip, selected.appeared), ("late.wav", 7))
        self.assertEqual(selected.plot.directory, self.usb.parent / "clips")
        self.health.side_effect = lambda url: ":8080/" in url
        self.assertEqual(sources.update(9).report.clip, "overlap.wav")

    def test_screen_readiness_tracks_audio_live_and_offline_even_if_database_is_busy(self):
        self.simulate()
        self.latest.side_effect = sqlite3.OperationalError("checkpoint")
        sources = self.sources()
        for tick, (healthy, live, available) in enumerate([
                (True, False, True), (False, False, False), (False, True, True), (False, False, False)]):
            self.health.return_value = healthy
            self.live = live
            if live:
                self.workers = {}
            self.assertIsNone(sources.update(tick))
            self.assertEqual((sources.live, sources.available), (live, available))


if __name__ == "__main__":
    unittest.main()

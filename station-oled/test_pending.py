"""Verify early OLED previews independently of recording and approval timing."""
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from display import Report, SIZE, phase_frame
from pending_detections import EarlyDisplay, PendingFeed, sse_pending
from station import run


NAMES = {"Cyanocitta cristata": ("Blue Jay", "blujay"),
         "Haemorhous mexicanus": ("House Finch", "houfin"),
         "Human vocal": ("Human vocal", ""), "Human whistle": ("Human whistle", ""),
         "Gun": ("Gun", ""), "Orchelimum agile": ("Agile Meadow Katydid", "")}


def event(scientific="Cyanocitta cristata", stamp=100, status="active"):
    return {"scientificName": scientific, "firstDetected": stamp,
            "sourceID": "microphone", "status": status, "hitCount": 2}


class PendingTests(unittest.TestCase):
    def test_sse_ignores_other_events_and_recovers_after_malformed_json(self):
        wire = (b": heartbeat\n\nevent: connected\ndata: {}\n\n"
                b"event: pending\ndata: nope\n\nevent: detection\ndata: []\n\n"
                b"event: pending\r\ndata: [\r\ndata: {\"status\":\"active\"}]\r\n\r\n"
                b"event: pending\ndata: []\n\n")
        self.assertEqual(list(sse_pending(BytesIO(wire))), [[{"status": "active"}], []])
        with self.assertRaises(ValueError):
            list(sse_pending(BytesIO(b"data: " + b"a" * 262144 + b"\n")))

    def test_feed_preserves_terminal_events_between_renderer_frames(self):
        feed = PendingFeed()
        for status in ("active", "rejected"):
            feed.publish([event(status=status)])
        self.assertTrue(feed.wake.is_set())
        self.assertEqual([s[0]["status"] for s in feed.drain()], ["active", "rejected"])
        self.assertFalse(feed.wake.is_set())
        self.assertEqual(feed.drain(), [])

    def test_only_known_birds_with_recent_valid_timestamps_get_a_preview(self):
        display = EarlyDisplay(NAMES)
        for item in [event("Gun"), event("Orchelimum agile"), event("Unknown"), event("Human vocal"), event("Human whistle"),
                     event(stamp=0), event(stamp=120), event(stamp="bad"), None]:
            display.update([item], 10, wall=110)
            self.assertIsNone(display.report)
        display.update([event()], 10, wall=110)
        self.assertEqual(display.report.code, "blujay")
        self.assertTrue(display.report.provisional)
        self.assertEqual(display.report.clip, "")

    def test_repeated_hits_do_not_restart_the_feature_timer_or_revive_rejections(self):
        display = EarlyDisplay(NAMES)
        display.update([event()], 10, wall=100)
        display.update([dict(event(), hitCount=8)], 20, wall=110)
        self.assertEqual(display.appeared, 10)
        display.update([event(status="rejected")], 22, wall=112)
        self.assertTrue(display.report.rejected)
        self.assertFalse(display.report.provisional)
        display.update([event()], 23, wall=113)
        self.assertTrue(display.report.rejected)
        self.assertEqual(display.appeared, 10)
        display.expire(69.9)
        self.assertIsNotNone(display.report)
        display.expire(70)
        self.assertIsNone(display.report)

    def test_save_promotes_preview_and_late_wav_without_restarting_timer(self):
        display = EarlyDisplay(NAMES)
        display.update([event()], 10, wall=100)
        display.update([event(status="approved")], 22, wall=112)
        saved = Report(17, "Blue Jay", "blujay", "10:30",
                       scientific_name="Cyanocitta cristata", detected_at=98)
        self.assertTrue(display.promote(saved))
        self.assertFalse(display.report.provisional)
        self.assertEqual(display.appeared, 10)
        with_clip = Report(17, "Blue Jay", "blujay", "10:30", "bird.wav", 3,
                           scientific_name="Cyanocitta cristata", detected_at=98)
        self.assertTrue(display.promote(with_clip))
        self.assertEqual(display.report.clip, "bird.wav")
        display.update([], 23, wall=113)
        display.expire(69.9)
        self.assertIsNotNone(display.report)
        display.expire(70)
        self.assertIsNone(display.report)

    def test_newer_candidate_survives_older_approval_and_rejection(self):
        display = EarlyDisplay(NAMES)
        display.update([event()], 10, wall=100)
        display.update([event(stamp=115)], 25, wall=115)
        old_save = Report(17, "Blue Jay", "blujay", "10:30", "old.wav",
                          scientific_name="Cyanocitta cristata", detected_at=98)
        self.assertFalse(display.promote(old_save))
        display.update([event(status="rejected"), event(stamp=115)], 26, wall=116)
        self.assertEqual(display.current.stamp, 115)
        self.assertTrue(display.report.provisional)
        self.assertEqual(display.appeared, 25)

    def test_later_saved_bird_wins_when_its_candidate_event_is_missing(self):
        display = EarlyDisplay(NAMES)
        display.update([event()], 10, wall=100)
        first = Report(17, "Blue Jay", "blujay", "10:30", "first.wav",
                       scientific_name="Cyanocitta cristata", detected_at=98)
        self.assertTrue(display.promote(first))
        second = Report(18, "House Finch", "houfin", "10:31", "second.wav",
                        scientific_name="Haemorhous mexicanus", detected_at=120)
        self.assertFalse(display.promote(second))
        self.assertIsNone(display.report)

    def test_lost_stream_clears_only_unconfirmed_preview_after_save_grace(self):
        display = EarlyDisplay(NAMES)
        display.update([event()], 10, wall=100)
        display.update([], 20, wall=110)
        display.update([], 24, wall=114)
        display.expire(24.9)
        self.assertIsNotNone(display.report)
        display.expire(25)
        self.assertIsNone(display.report)

    def test_provisional_frame_has_checking_caption_and_no_saved_audio_plot(self):
        display = EarlyDisplay(NAMES)
        display.update([event()], 0, wall=100)
        from display import write
        with patch("display.write", wraps=write) as lettering:
            phase_frame("bird", display.report, current_clock="10:30", feature_age=1,
                        spectrum=Image.new("1", (32, 32), 255))
            self.assertIn("Checking", [c.args[1] for c in lettering.call_args_list])
            self.assertNotIn("Audio", [c.args[1] for c in lettering.call_args_list])

    def test_approval_keeps_checking_until_the_plot_is_ready_then_switches_directly(self):
        from display import write
        saved = Report(17, "Blue Jay", "blujay", "10:30", "bird.wav")
        with patch("display.write", wraps=write) as lettering:
            phase_frame("bird", saved, current_clock="10:30", feature_age=13)
            self.assertIn("Checking", [c.args[1] for c in lettering.call_args_list])
            lettering.reset_mock()
            phase_frame("bird", saved, current_clock="10:30", feature_age=16,
                        spectrum=Image.new("1", (32, 32), 255))
            self.assertIn("Audio", [c.args[1] for c in lettering.call_args_list])
            self.assertNotIn("Checking", [c.args[1] for c in lettering.call_args_list])

    def test_rejection_explains_missing_recording_without_claiming_saved_audio(self):
        from display import write
        display = EarlyDisplay(NAMES)
        display.update([event()], 0, wall=100)
        display.update([event(status="rejected")], 13, wall=113)
        with patch("display.write", wraps=write) as lettering:
            phase_frame("bird", display.report, current_clock="10:30", feature_age=13,
                        spectrum=Image.new("1", (32, 32), 255))
            words = [c.args[1] for c in lettering.call_args_list]
            self.assertIn("Not", words)
            self.assertIn("saved", words)
            self.assertNotIn("Audio", words)
            self.assertNotIn("Checking", words)

    def test_runner_wakes_sleeping_panel_before_save_and_promotes_without_timer_reset(self):
        now, wall = 0.0, 1000020
        observed, polls = [], []
        pending = event(stamp=wall + 30)
        updates = [(30.1, [pending]), (31.6, [dict(pending, hitCount=3)]),
                   (42.1, [dict(pending, status="approved")]), (42.2, [])]
        history = Report(1, "House Finch", "houfin", "10:00")
        saved = Report(2, "Blue Jay", "blujay", "10:30", "bird.wav", 3,
                       scientific_name="Cyanocitta cristata", detected_at=wall + 28)

        class Feed:
            def drain(self):
                result = []
                while updates and updates[0][0] <= now:
                    result.append(updates.pop(0)[1])
                return result

            def wait(self, seconds):
                nonlocal now
                target = now + seconds
                if updates:
                    target = min(target, updates[0][0])
                now = round(target, 6)
                if now >= 122:
                    raise KeyboardInterrupt

        def latest(*_):
            polls.append(now)
            return saved if now >= 43 else history

        def render(mode, report, **kwargs):
            observed.append((now, mode, report, kwargs["feature_age"]))
            return phase_frame(mode, report, **kwargs)

        args = SimpleNamespace(database=Path("observations.db"), clips=None, build=None, model_version="2.4")
        with patch("station.latest", side_effect=latest), patch("station.boot_animation", return_value=[]), \
             patch("station.boot_frame", return_value=Image.new("1", SIZE)), \
             patch("station.time.monotonic", side_effect=lambda: now), \
             patch("pending_detections.time.time", side_effect=lambda: wall + now), \
             patch("station.phase_frame", side_effect=render), patch("station.CallPlot") as plot, \
             self.assertRaises(KeyboardInterrupt):
            plot.return_value.update.return_value = None
            run(Mock(), args, NAMES, lambda: None, lambda: True, pending_feed=Feed())
        early = next(row for row in observed if row[1] == "bird")
        self.assertEqual(early[0], 30.1)  # Event interrupts the sleeping panel's one-second wait.
        self.assertTrue(early[2].provisional)
        confirmed = next(row for row in observed if row[1] == "bird" and not row[2].provisional)
        self.assertGreaterEqual(confirmed[0], 43)
        self.assertAlmostEqual(confirmed[3], confirmed[0] - 30.1)
        self.assertTrue(any(90.1 <= t < 120 and mode == "off" for t, mode, *_ in observed))
        self.assertTrue(any(120 <= t < 121 and mode == "listening" for t, mode, *_ in observed))
        self.assertTrue(all(b - a >= 1 for a, b in zip(polls[1:], polls[2:])))


if __name__ == "__main__":
    unittest.main()

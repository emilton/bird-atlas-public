"""Check OLED timing, preemption and hardware calls without an attached bonnet."""
from concurrent.futures import Future
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import wave

import numpy as np
from PIL import Image

from display import ICON_Y, Report, SIZE, boot_animation, phase_frame, screen_phase
from station import CallPlot, Panel, call_tile, capture_running, latest, live_capture_running, run
from wifi import WifiStatus


class BehaviorTests(unittest.TestCase):
    def test_latest_ignores_nonbird_species_with_incorrect_aves_metadata(self):
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "observations.db"
            con = sqlite3.connect(db)
            try:
                con.executescript("""
                    CREATE TABLE detections(id, label_id, detected_at, clip_name, begin_time);
                    CREATE TABLE labels(id, scientific_name, label_type_id, taxonomic_class_id);
                    CREATE TABLE label_types(id, name);
                    CREATE TABLE taxonomic_classes(id, name);
                    INSERT INTO label_types VALUES(1,'species');
                    INSERT INTO taxonomic_classes VALUES(1,'Aves');
                    INSERT INTO labels VALUES(1,'Turdus migratorius',1,1),(2,'Orchelimum agile',1,1),
                        (3,'Gun',1,1),(4,'Engine',1,1),(5,'Noise',1,NULL);
                    INSERT INTO detections VALUES(1,1,1796450000,'bird.wav',NULL),
                        (2,2,1796450001,'insect.wav',NULL),(3,3,1796450002,'gun.wav',NULL),
                        (4,4,1796450003,'engine.wav',NULL),(5,5,1796450004,'noise.wav',NULL);
                """)
            finally:
                con.close()
            self.assertEqual(latest(db, {}).id, 1)
            con = sqlite3.connect(db)
            try:
                con.execute("DELETE FROM detections WHERE id=1")
                con.commit()
            finally:
                con.close()
            self.assertIsNone(latest(db, {}))

    def test_listening_follows_the_recorder_pcm(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / "card"
            status = root / "Zero_1/pcm0c/sub0/status"
            status.parent.mkdir(parents=True)
            with patch("station.Path", return_value=root):
                self.assertFalse(capture_running(marker))
                marker.write_text("Zero_1\n")
                status.write_text("closed\n")
                self.assertFalse(capture_running(marker))
                status.write_text("state: RUNNING\nowner_pid: 123\n")
                self.assertTrue(capture_running(marker))

    def test_live_feed_requires_a_current_lease_and_actual_audio_capture(self):
        with TemporaryDirectory() as tmp, patch('station.Leases') as leases:
            root = Path(tmp)
            status = root / 'card0/pcm0c/sub0/status'
            status.parent.mkdir(parents=True)
            with patch('station.Path', return_value=root):
                leases.return_value.read.return_value = {'paused': True}
                status.write_text('closed\n')
                self.assertFalse(live_capture_running())
                status.write_text('state: RUNNING\nowner_pid: 123\n')
                self.assertTrue(live_capture_running())
                leases.return_value.read.return_value = {'paused': False}
                self.assertFalse(live_capture_running())

    def test_live_feed_wakes_the_display_without_a_recorder_or_database(self):
        now = 0.0
        observed = []

        def advance(seconds):
            nonlocal now
            now += seconds
            if now >= 3:
                raise KeyboardInterrupt

        def render(mode, report, **kwargs):
            observed.append((mode, kwargs['live_feed']))
            return phase_frame(mode, report, **kwargs)

        args = SimpleNamespace(database=Path('observations.db'), clips=None, build=None, model_version='2.4')
        with patch('station.latest', side_effect=sqlite3.OperationalError('not ready')), \
             patch('station.boot_animation', return_value=[]), \
             patch('station.boot_frame', return_value=Image.new('1', SIZE)), \
             patch('station.time.monotonic', side_effect=lambda: now), \
             patch('station.time.time', side_effect=lambda: now), \
             patch('station.time.sleep', side_effect=advance), \
             patch('station.phase_frame', side_effect=render), self.assertRaises(KeyboardInterrupt):
            run(lambda frame: None, args, {}, lambda: None, lambda: False, live_feed=lambda: now < 1)
        self.assertEqual(observed[0], ('listening', True))
        self.assertEqual(observed[-1], ('waiting', False))

    def test_live_feed_frame_distinguishes_listening_from_recognition(self):
        from display import clock_and_label
        with patch('display.clock_and_label', wraps=clock_and_label) as label:
            phase_frame('listening', current_clock='10:30', wifi=None, live_feed=True)
            self.assertEqual(label.call_args.args[2], ['live', 'feed'])

    def test_three_complete_matching_launch_passes(self):
        frames = list(boot_animation(Image.new("1", SIZE)))
        signatures = [(im.tobytes(), ms) for im, ms in frames]
        n = len(frames) // 3
        self.assertGreater(len(set(im for im, _ in signatures)), 2)
        self.assertEqual(signatures, signatures[:n] * 3)
        self.assertEqual(sum(ms for _, ms in signatures), 9000)

    def test_idle_boundaries_survive_skipped_ticks(self):
        for now, mode, end in [(0, "listening", 10), (9.99, "listening", 10),
                               (10, "notice", 20), (19.99, "notice", 20), (20, "off", 43),
                               (42.99, "off", 43), (43, "listening", 53), (52.99, "listening", 53),
                               (53, "off", 103), (300043, "listening", 300053)]:
            with self.subTest(now=now):
                actual_mode, deadline = screen_phase(now, 0, wall_time=now + 17)
                self.assertEqual(actual_mode, mode)
                self.assertAlmostEqual(deadline, end)

    def test_heartbeat_aligns_different_uptimes_and_detection_histories(self):
        for wall, mode, remaining in [(3599.5, "off", .5), (3600, "listening", 10),
                                       (3609.5, "listening", .5), (3610, "off", 50)]:
            for now, started, detected in [(600, 0, None), (12345, 1000, 12000)]:
                with self.subTest(wall=wall, now=now):
                    self.assertEqual(screen_phase(now, started, detected, wall_time=wall),
                                     (mode, now + remaining))

    def test_readiness_window_cannot_replay_the_startup_notice(self):
        for started in (5, 15, 80, 145):
            for now in (started, started + 9.99, started + 10, started + 19.99):
                mode, _ = screen_phase(now, started, wall_time=now + 17, startup_since=0)
                if now >= 20:
                    self.assertNotEqual(mode, 'notice')
                if now < started + 10:
                    self.assertEqual(mode, 'listening')

    def test_clock_corrections_realign_heartbeat_without_changing_bird_duration(self):
        self.assertEqual(screen_phase(100, 0, wall_time=3599), ("off", 101))
        self.assertEqual(screen_phase(101, 0, wall_time=7200), ("listening", 111))
        self.assertEqual(screen_phase(102, 0, wall_time=3550), ("off", 152))
        for wall in (0, 3599, 7200):
            self.assertEqual(screen_phase(104.99, 0, 45, wall_time=wall), ("bird", 105))
        self.assertEqual(screen_phase(105, 0, 45, wall_time=7222), ("off", 143))

    def test_detection_interrupts_every_idle_phase(self):
        for hit, mode, end in [(4, "off", 103), (15, "off", 103),
                               (35, "off", 103), (43, "listening", 113)]:
            with self.subTest(hit=hit):
                self.assertEqual(screen_phase(hit, 0, hit, wall_time=hit + 17), ("bird", hit + 60))
                self.assertEqual(screen_phase(hit + 59.99, 0, hit, wall_time=hit + 76.99), ("bird", hit + 60))
                self.assertEqual(screen_phase(hit + 60, 0, hit, wall_time=hit + 77), (mode, end))

    def test_microphone_repeats_two_one_zero_waves_four_times_per_second(self):
        observed = []
        for phase in (0, .25, .5, .75, 1, 1.25):
            frame = phase_frame("listening", current_clock="10:30", phase=phase, wifi=None)
            observed.append((bool(frame.getpixel((2, ICON_Y + 7))), bool(frame.getpixel((5, ICON_Y + 9)))))
        self.assertEqual(observed, [(True, True), (False, True), (False, False)] * 2)

    def test_slow_poll_and_panel_write_do_not_skip_wave_stages(self):
        now = 0.0
        calls = 0
        observed = []

        def latest(*_):
            nonlocal now, calls
            calls += 1
            if calls == 3:
                now += .45
            return None

        def present(frame):
            nonlocal now
            observed.append(bool(frame.getpixel((2, ICON_Y + 7)))
                            + bool(frame.getpixel((5, ICON_Y + 9))))
            now += .12  # Real I2C writes consume part of the quarter-second interval.

        def advance(seconds):
            nonlocal now
            now += seconds
            if len(observed) >= 9:
                raise KeyboardInterrupt

        args = SimpleNamespace(database=Path('observations.db'), clips=None, build=None, model_version='2.4')
        with patch('station.latest', side_effect=latest), patch('station.boot_animation', return_value=[]), \
             patch('station.boot_frame', return_value=Image.new('1', SIZE)), \
             patch('station.time.monotonic', side_effect=lambda: now), \
             patch('station.time.time', side_effect=lambda: now), \
             patch('station.time.sleep', side_effect=advance), self.assertRaises(KeyboardInterrupt):
            run(present, args, {}, lambda: None, lambda: True)
        self.assertEqual(observed, [2, 1, 0] * 3)

    def test_sleep_and_wake_preload_the_rotated_frame(self):
        driver = Mock()
        panel = Panel(driver, 90)
        frame = Image.new("1", SIZE, 255)
        for value in (frame, frame, None, None, frame):
            panel.present(value)
        self.assertEqual([call[0] for call in driver.method_calls],
                         ["image", "show", "poweroff", "image", "show", "write_cmd"])
        self.assertEqual(driver.image.call_args.args[0].size, (128, 32))
        driver.write_cmd.assert_called_once_with(0xAF)

    def test_late_recording_and_superseded_plot(self):
        a = Report(1, "Blue Jay", "blujay", "07:41", "a.wav")
        b = Report(2, "Blue Jay", "blujay", "07:42", "b.wav")
        first, missing, retry = Future(), Future(), Future()
        first.set_running_or_notify_cancel()  # The old calculation can finish after replacement.
        worker = Mock()
        worker.submit.side_effect = [first, missing, retry]
        plot = CallPlot(worker, Path("clips"))
        self.assertIsNone(plot.update(a))
        self.assertIsNone(plot.update(b))
        first.set_result("first bird's tile")
        missing.set_result(None)
        self.assertIsNone(plot.update(b))
        retry.set_result("second bird's tile")
        self.assertEqual(plot.update(b), "second bird's tile")
        self.assertEqual(plot.update(b), "second bird's tile")
        self.assertIsNone(plot.update(None))
        self.assertEqual(worker.submit.call_count, 3)

    def test_real_pcm_uses_the_latest_detections_clip_and_time(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp).resolve()
            db = directory / "observations.db"
            with sqlite3.connect(db) as con:
                con.executescript("""
                    CREATE TABLE detections(id, label_id, detected_at, clip_name, begin_time);
                    CREATE TABLE labels(id, scientific_name, label_type_id, taxonomic_class_id);
                    CREATE TABLE label_types(id, name);
                    CREATE TABLE taxonomic_classes(id, name);
                    INSERT INTO label_types VALUES(1,'species');
                    INSERT INTO taxonomic_classes VALUES(1,'Aves');
                    INSERT INTO labels VALUES(1,'Cyanocitta cristata',1,1);
                    INSERT INTO detections VALUES(1,1,100,'old.wav',NULL),(2,1,109,'hit.wav',100000);
                """)
            hit = latest(db, {})
            self.assertEqual((hit.id, hit.clip, hit.call_offset), (2, "hit.wav", 9))
            self.assertIsNone(call_tile(directory, hit.clip, hit.call_offset))
            # Only the reported window contains a 3 kHz call. The middle is silent.
            rate = 16000
            pcm = np.zeros(12 * rate, dtype="<i2")
            pcm[8*rate:10*rate] = 12000 * np.sin(2*np.pi*3000*np.arange(2*rate) / rate)
            with wave.open(str(directory / hit.clip), "wb") as wav:
                wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
                wav.writeframes(pcm.tobytes())
            self.assertIsNone(call_tile(directory, hit.clip).getbbox())
            tile = np.asarray(call_tile(directory, hit.clip, hit.call_offset))
            self.assertGreater(tile[19:21].sum(), 25)
            padded = np.asarray(call_tile(directory, hit.clip, 4))
            self.assertGreater(padded[19:21].sum(), 10)
            self.assertIsNone(call_tile(directory, "old.wav", hit.call_offset))

    def test_runner_ignores_history_and_restarts_for_a_new_id_of_the_same_species(self):
        now = 0.0
        transitions = []
        render_times = []
        poll_times = []
        wave_steps = []
        history = Report(1, "Northern Cardinal", "norcar", "06:00")
        new = Report(2, "Blue Jay", "blujay", "07:41")
        repeat = Report(3, "Blue Jay", "blujay", "07:42")

        def latest(*_):
            poll_times.append(now)
            return repeat if now >= 137 else new if now >= 112 else history

        def advance(duration):
            nonlocal now
            now = round(now + duration, 6)
            if now >= 253:
                raise KeyboardInterrupt

        def render(mode, report, **kwargs):
            render_times.append(now)
            if mode == "listening":
                wave_steps.append(kwargs['mic_waves'])
            state = (mode, report.id if mode == "bird" else None)
            if not transitions or transitions[-1][1:] != state:
                transitions.append((now, *state))
            return phase_frame(mode, report, **kwargs)

        args = SimpleNamespace(database=Path("observations.db"), clips=None, capture_card_file=None, rotation=90,
                               build=None, model_version="2.4")
        with patch("station.latest", side_effect=latest), patch("station.time.monotonic", side_effect=lambda: now), \
             patch("station.time.time", side_effect=lambda: now), \
             patch("station.time.sleep", side_effect=advance), patch("station.phase_frame", side_effect=render), \
             patch("station.boot_frame", return_value=Image.new("1", SIZE)), self.assertRaises(KeyboardInterrupt):
            run(Mock(), args, {}, lambda: WifiStatus("hotspot"), lambda: True)
        self.assertEqual(transitions, [
            (9, "listening", None), (19, "notice", None), (29, "off", None),
            (60, "listening", None), (70, "off", None), (112, "bird", 2), (137, "bird", 3),
            (197, "off", None), (240, "listening", None), (250, "off", None),
        ])
        self.assertIn(.25, [b - a for a, b in zip(render_times, render_times[1:])])
        self.assertTrue(all(b - a >= 1 for a, b in zip(poll_times, poll_times[1:])))
        self.assertEqual(wave_steps[:12], [2, 1, 0] * 4)

    def test_waiting_sleeps_and_recorder_readiness_or_detection_wakes_it(self):
        now = 0.0
        transitions = []
        sleeping = []
        new = Report(2, "Blue Jay", "blujay", "07:41")

        def advance(duration):
            nonlocal now
            now = round(now + duration, 6)
            if now >= 250:
                raise KeyboardInterrupt

        def render(mode, report, **kwargs):
            state = (mode, report.id if mode == "bird" else None)
            if not transitions or transitions[-1][1:] != state:
                transitions.append((now, *state))
            return phase_frame(mode, report, **kwargs)

        args = SimpleNamespace(database=Path("observations.db"), clips=None, build=None, model_version="2.4")
        with patch("station.latest", side_effect=lambda *_: new if now >= 247 else None), \
             patch("station.time.monotonic", side_effect=lambda: now), \
             patch("station.time.time", side_effect=lambda: now), \
             patch("station.time.sleep", side_effect=advance), patch("station.phase_frame", side_effect=render), \
             patch("station.boot_frame", return_value=Image.new("1", SIZE)), self.assertRaises(KeyboardInterrupt):
            run(lambda frame: sleeping.append(now) if frame is None else None, args, {},
                lambda: WifiStatus("hotspot"), lambda: 80 <= now < 145 or now >= 247)
        self.assertEqual(transitions, [
            (9, "waiting", None), (19, "notice", None), (29, "off", None),
            (60, "waiting", None), (70, "off", None), (80, "listening", None),
            (90, "off", None), (120, "listening", None),
            (130, "off", None), (145, "waiting", None), (155, "off", None),
            (180, "waiting", None), (190, "off", None),
            (240, "waiting", None), (247, "bird", 2),
        ])
        self.assertIn(79, sleeping)
        self.assertIn(239, sleeping)
        self.assertNotIn(80, sleeping)
        self.assertNotIn(247, sleeping)

    def test_live_listening_transitions_do_not_repeat_screen_off_notice(self):
        now = 0.0
        notices = []
        observed = []

        def advance(seconds):
            nonlocal now
            now += seconds
            if now >= 150:
                raise KeyboardInterrupt

        def render(mode, report, **kwargs):
            if mode == 'notice':
                notices.append(now)
            if mode == 'listening':
                observed.append((now, kwargs['live_feed']))
            return phase_frame(mode, report, **kwargs)

        args = SimpleNamespace(database=Path('observations.db'), clips=None, build=None, model_version='2.4')
        with patch('station.latest', return_value=None), patch('station.boot_animation', return_value=[]), \
             patch('station.boot_frame', return_value=Image.new('1', SIZE)), \
             patch('station.time.monotonic', side_effect=lambda: now), \
             patch('station.time.time', side_effect=lambda: now), \
             patch('station.time.sleep', side_effect=advance), patch('station.phase_frame', side_effect=render), \
             self.assertRaises(KeyboardInterrupt):
            run(Mock(), args, {}, lambda: None, lambda: True,
                live_feed=lambda: 40 <= now < 55 or 80 <= now < 95)
        self.assertEqual(notices, list(range(10, 20)))
        self.assertIn((40, True), observed)
        self.assertIn((55, False), observed)
        self.assertIn((80, True), observed)
        self.assertIn((95, False), observed)

    def test_waiting_for_database_sleeps_and_readiness_wakes_it(self):
        now = 0.0
        transitions = []

        def latest(*_):
            if now < 80:
                raise sqlite3.OperationalError("database not ready")
            return None

        def advance(duration):
            nonlocal now
            now = round(now + duration, 6)
            if now >= 82:
                raise KeyboardInterrupt

        def render(mode, report, **kwargs):
            if not transitions or transitions[-1][1] != mode:
                transitions.append((now, mode))
            return phase_frame(mode, report, **kwargs)

        args = SimpleNamespace(database=Path("observations.db"), clips=None, build=None, model_version="2.4")
        with patch("station.latest", side_effect=latest), \
             patch("station.time.monotonic", side_effect=lambda: now), \
             patch("station.time.time", side_effect=lambda: now), \
             patch("station.time.sleep", side_effect=advance), patch("station.phase_frame", side_effect=render), \
             patch("station.boot_frame", return_value=Image.new("1", SIZE)), self.assertRaises(KeyboardInterrupt):
            run(Mock(), args, {}, lambda: WifiStatus("hotspot"), lambda: True)
        self.assertEqual(transitions, [(9, "waiting"), (19, "notice"), (29, "off"),
                                       (60, "waiting"), (70, "off"), (80, "listening")])


if __name__ == "__main__":
    unittest.main()

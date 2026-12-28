"""Check recorder readiness, saved detections and native call plots."""
from concurrent.futures import Future
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import wave

import numpy as np

from display import Report
from station import CallPlot, DisplayRecorder, call_tile, capture_running, latest, live_capture_running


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

    def test_collects_a_late_plot_during_retry_backoff(self):
        bird = Report(1, "Blue Jay", "blujay", "07:41", "late.wav")
        first, second = Future(), Future()
        worker = Mock()
        worker.submit.side_effect = [first, second]
        plot = CallPlot(worker, Path("clips"))
        with patch("station.time.monotonic", side_effect=[0, 11, 12, 13]):
            self.assertIsNone(plot.update(bird))
            first.set_result(None)
            self.assertIsNone(plot.update(bird))
            self.assertIsNone(plot.update(bird))
            second.set_result("finished")
            self.assertEqual(plot.update(bird), "finished")
        self.assertEqual(worker.submit.call_count, 2)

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
            self.assertEqual(tile.shape, (48, 112))
            self.assertGreater(tile[28:31].sum(), 25)
            padded = np.asarray(call_tile(directory, hit.clip, 4))
            self.assertGreater(padded[28:31].sum(), 10)
            self.assertIsNone(call_tile(directory, "old.wav", hit.call_offset))

    def test_baseline_same_species_late_audio_and_database_reset(self):
        old = Report(90, "Blue Jay", "blujay", "07:41")
        latest = Report(91, "Blue Jay", "blujay", "07:41")
        clip = Report(91, "Blue Jay", "blujay", "07:41", "bird.wav")
        with patch("station.latest", side_effect=[old, old, latest, clip, sqlite3.OperationalError(), old]):
            recorder = DisplayRecorder(Path(__file__), Path("clips"), {}, Mock())
            recorder.poll(0)
            self.assertIsNone(recorder.report)
            recorder.poll(1)
            self.assertEqual((recorder.report, recorder.appeared), (latest, 1))
            recorder.poll(4)
            self.assertEqual((recorder.report, recorder.appeared), (clip, 1))
            recorder.poll(5)
            self.assertFalse(recorder.available)
            self.assertEqual(recorder.report, clip)
            recorder.poll(6)
            self.assertTrue(recorder.available)
            self.assertIsNone(recorder.report)


if __name__ == "__main__":
    unittest.main()

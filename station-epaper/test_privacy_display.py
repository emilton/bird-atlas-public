"""Follow real saved rows and transient panel events without publishing guesses."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import wave

from PIL import Image

import station
from epaper_layout import PLOT_SIZE, render
from pending_detections import PendingFeed


CROW = "Corvus brachyrhynchos"
FINCH = "Spinus tristis"
NAMES = {
    CROW: ("American Crow", "amecro"),
    FINCH: ("American Goldfinch", "amegfi"),
    "Dog": ("Dog", ""),
    "Human vocal": ("Human vocal", ""),
}
EPOCH = 1797976100


class PrivateDisplayTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.args = SimpleNamespace(driver="epd2in13-v4", database=self.root / "observations.db",
                                    clips=self.root / "clips", build=self.root / "build.json")
        self.args.clips.mkdir()
        self.db = sqlite3.connect(self.args.database, isolation_level=None)
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE detections(id INTEGER PRIMARY KEY, label_id, detected_at, clip_name, begin_time);
            CREATE TABLE labels(id INTEGER PRIMARY KEY, scientific_name, label_type_id, taxonomic_class_id);
            CREATE TABLE label_types(id INTEGER PRIMARY KEY, name);
            CREATE TABLE taxonomic_classes(id INTEGER PRIMARY KEY, name);
            INSERT INTO label_types VALUES (1, 'species'), (2, 'sound_event'), (3, 'human');
            INSERT INTO taxonomic_classes VALUES (1, 'Aves');
        """)
        self.db.executemany("INSERT INTO labels VALUES (?, ?, ?, ?)", [
            (1, CROW, 1, 1), (2, FINCH, 1, 1), (3, "Dog", 2, None), (4, "Human vocal", 3, None)])
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.addCleanup(self.worker.shutdown)
        self.capturing = True
        self.live = False
        self.feed = PendingFeed(NAMES, since=EPOCH)
        self.sources = self.make_sources(self.feed)

    def make_sources(self, feed):
        sources = station.DisplaySources(self.args, NAMES, self.worker, lambda: self.capturing,
                                         lambda: self.live, pending=feed)
        self.addCleanup(sources.close)
        return sources

    def event(self, species, start, status="active"):
        self.feed.publish([dict(scientificName=species, firstDetected=EPOCH + start,
                                sourceID="mic", status=status)],
                          wall=EPOCH + start + (0 if status == "active" else 12))

    def save(self, species, when, clip=""):
        return self.db.execute("""
            INSERT INTO detections(label_id, detected_at, clip_name, begin_time)
            SELECT id, ?, ?, ? FROM labels WHERE scientific_name = ?
        """, (EPOCH + when, clip, (EPOCH + when - 3) * 1000, species)).lastrowid

    def test_approval_only_becomes_saved_with_a_real_row_for_five_minutes(self):
        self.event(CROW, 10)
        first = self.sources.update(10).report
        self.assertEqual((first.code, first.saved, first.clip), ("amecro", False, ""))
        self.assertLess(first.id, 0)
        self.event(CROW, 10, "approved")
        self.assertEqual(self.sources.update(22).report, first)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM detections").fetchone(), (0,))
        row = self.save(CROW, 19)  # A higher scoring hit during Checking.
        source = self.sources.update(23)
        self.assertEqual((source.report.id, source.report.saved, source.appeared), (row, True, 23))
        self.assertEqual(self.sources.update(322.99).report.id, row)
        self.assertIsNone(self.sources.update(323))
        self.assertIsNone(self.sources.update(324))

    def test_late_clip_and_real_plot_keep_the_original_save_time(self):
        self.event(FINCH, 2)
        source = self.sources.update(2)
        self.assertIsNone(source.plot.update(source.report))
        self.assertIsNone(source.plot.pending)
        row = self.save(FINCH, 0)
        self.assertTrue(self.sources.update(15).report.saved)
        self.db.execute("UPDATE detections SET clip_name='late.wav' WHERE id=?", (row,))
        source = self.sources.update(19)
        self.assertEqual(source.report.clip, "late.wav")
        self.assertIsNone(source.plot.update(source.report))
        self.assertIsNone(source.plot.pending.result(timeout=5))
        with wave.open(str(self.args.clips / "late.wav"), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", ""))
            wav.writeframes(b"\x00\x40\x00\xc0\x00\x00\x00\x00" * 16000)
        self.assertIsNone(source.plot.update(source.report))
        source.plot.pending.result(timeout=5)
        tile = source.plot.update(source.report)
        self.assertEqual(tile.size, PLOT_SIZE)
        self.assertIsNotNone(tile.getbbox())
        self.assertEqual(self.sources.update(314).appeared, 15)
        self.assertIsNone(self.sources.update(315))

    def test_delayed_approval_and_save_cannot_replace_a_newer_check(self):
        self.event(CROW, 10)
        self.sources.update(10)
        self.event(FINCH, 15)
        checking = self.sources.update(15).report
        self.event(CROW, 10, "approved")
        self.save(CROW, 8)
        self.assertEqual(self.sources.update(23).report, checking)
        self.event(FINCH, 15, "rejected")
        self.assertIsNone(self.sources.update(27))
        self.assertIsNone(self.sources.update(28))

    def test_matching_row_wins_even_when_two_saves_arrive_together(self):
        self.event(CROW, 10)
        self.sources.update(10)
        self.event(FINCH, 13)
        self.sources.update(13)
        match = self.save(FINCH, 11, "finch.wav")
        self.save(CROW, 8, "crow.wav")
        for now in (26, 27):
            saved = self.sources.update(now).report
            self.assertEqual((saved.id, saved.clip, saved.saved), (match, "finch.wav", True))

    def test_interruption_and_rejection_do_not_restore_an_older_sighting(self):
        self.save(CROW, 1)
        self.assertTrue(self.sources.update(14).report.saved)
        self.event(FINCH, 17)
        self.assertFalse(self.sources.update(17).report.saved)
        self.event(FINCH, 17, "rejected")
        self.assertIsNone(self.sources.update(29))
        self.assertIsNone(self.sources.update(30))
        self.event(CROW, 31)
        self.assertFalse(self.sources.update(31).report.saved)
        self.event(CROW, 31, "rejected")
        self.assertIsNone(self.sources.update(43))

    def test_old_rejection_does_not_clear_a_newer_candidate(self):
        self.event(CROW, 10)
        self.sources.update(10)
        self.event(FINCH, 15)
        checking = self.sources.update(15).report
        self.event(CROW, 10, "rejected")
        self.assertEqual(self.sources.update(22).report, checking)
        self.save(FINCH, 13)
        self.assertTrue(self.sources.update(28).report.saved)

    def test_environmental_portraits_and_human_exclusion_in_both_paths(self):
        virtual = self.make_sources(None)
        self.event("Human vocal", 2)
        self.save("Human vocal", 0)
        self.assertIsNone(self.sources.update(2))
        self.event("Dog", 3)
        checking = self.sources.update(3).report
        self.assertEqual((checking.code, checking.saved), ("envdog", False))
        self.event("Dog", 3, "approved")
        self.save("Dog", 1)
        self.save("Human vocal", 2)
        dog = self.sources.update(16).report
        self.assertEqual((dog.code, dog.saved), ("envdog", True))
        self.assertIsNone(virtual.update(16))
        self.save(CROW, 17)
        self.assertEqual(virtual.update(30).report.code, "amecro")

    def test_capture_pause_or_live_listener_discards_pending_and_saved_history(self):
        self.event(CROW, 1)
        self.assertIsNotNone(self.sources.update(1))
        self.capturing = False
        self.event(FINCH, 3)
        self.save(CROW, 1)
        self.assertIsNone(self.sources.update(4))
        self.capturing = True
        self.assertIsNone(self.sources.update(5))
        self.live = True
        self.event(CROW, 8)
        self.assertIsNone(self.sources.update(8))
        self.live = False
        self.assertIsNone(self.sources.update(9))
        self.event(CROW, 8)
        self.assertIsNone(self.sources.update(10))
        self.event(FINCH, 21)
        self.assertEqual(self.sources.update(21).report.code, "amegfi")

    def test_stream_loss_expires_checking_and_preserves_saved_fallback(self):
        self.save(CROW, -10)
        restarted = self.make_sources(self.feed)
        self.assertIsNone(restarted.update(1))
        self.event(FINCH, 5)
        checking = restarted.update(5).report
        self.assertEqual(restarted.update(34.99).report, checking)
        self.assertIsNone(restarted.update(35))
        self.save(CROW, 37)
        self.assertTrue(restarted.update(51).report.saved)

    def test_clearly_newer_save_breaks_a_stalled_check(self):
        self.event(CROW, 5)
        self.assertFalse(self.sources.update(5).report.saved)
        row = self.save(FINCH, 19)
        self.assertEqual(self.sources.update(33).report.id, row)

    def test_new_call_from_same_species_gets_its_own_five_minutes(self):
        self.event(CROW, 1)
        self.sources.update(1)
        first = self.save(CROW, 2)
        self.assertEqual(self.sources.update(14).report.id, first)
        self.event(CROW, 45)
        self.assertFalse(self.sources.update(45).report.saved)
        second = self.save(CROW, 43)
        self.assertEqual(self.sources.update(58).report.id, second)
        self.assertEqual(self.sources.update(357).report.id, second)
        self.assertIsNone(self.sources.update(358))

    def test_late_row_after_rejection_does_not_restore_superseded_check(self):
        self.event(CROW, 10)
        self.sources.update(10)
        self.event(FINCH, 17)
        self.sources.update(17)
        self.event(FINCH, 17, "rejected")
        self.assertIsNone(self.sources.update(29))
        self.save(CROW, 18)  # A stronger later hit for the first candidate.
        self.assertIsNone(self.sources.update(30))

    def test_checking_never_leaks_to_preview_even_during_plot_loading(self):
        self.event(CROW, 2)
        checking = self.sources.update(2).report
        saved = replace(checking, id=1, saved=True)
        for horizontal in (False, True):
            with self.subTest(horizontal=horizontal), patch("station.time.strftime", return_value="12:04"):
                panel, publisher = Mock(), Mock()
                present = station.panel_presenter(panel, publisher, lambda: None)
                pixels = render(checking, horizontal=horizontal)
                confirmed = render(saved, horizontal=horizontal)
                # The panel no longer draws a status label. Only the page state
                # distinguishes these frames for the website privacy filter.
                self.assertEqual(pixels, confirmed)
                self.assertEqual(pixels, render(checking, horizontal=horizontal,
                                                spectrum=Image.new("1", PLOT_SIZE, 255)))
                panel.present.return_value, panel.page = pixels, "checking"
                present(pixels, page="checking")
                masked = render(horizontal=horizontal, updated="12:04")
                self.assertNotEqual(pixels, masked)
                publisher.present.assert_called_once_with(masked)
                present(None)  # The panel still holds the previous frame while a WAV loads.
                publisher.present.assert_called_with(masked)
                self.assertEqual(publisher.present.call_count, 2)
                panel.present.return_value, panel.page = confirmed, "bird"
                present(confirmed, page="bird")
                publisher.present.assert_called_with(confirmed)


if __name__ == "__main__":
    unittest.main()

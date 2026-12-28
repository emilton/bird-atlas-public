"""Use local dates, simulated panel time and small real WAVs. No device I/O."""
from concurrent.futures import Future
from datetime import datetime, timedelta
from functools import partial
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, patch
import wave

import numpy as np
from PIL import Image

from call_replay import CallReplay
from display import Report
import epaper
import epaper_layout
from replay_sun import cutoff_epoch
import station


class ImmediateWorker:
    def submit(self, fn, *args):
        future = Future()
        try:
            future.set_result(fn(*args))
        except Exception as exc:
            future.set_exception(exc)
        return future


class ReplayTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / "last.json"
        self.addCleanup(time.tzset)
        env = patch.dict(os.environ, HOME=tmp.name, TZ="America/Chicago")
        env.start()
        self.addCleanup(env.stop)
        time.tzset()
        os.environ.pop("BIRD_ATLAS_LATITUDE", None)
        os.environ.pop("BIRD_ATLAS_LONGITUDE", None)
        self.start = datetime(2026, 12, 23, 20)
        self.day = self.start.date()
        self.base = self.start.timestamp()
        self.tile = Image.new("1", epaper_layout.PLOT_SIZE, 255)
        self.calls = [(Report(i, "Blue Jay", "blujay", f"10:{33+i:02}",
                             detected_at=self.base-36000+60*i), self.tile) for i in (1, 2, 3)]
        self.load = Mock(side_effect=lambda day, last, wall: next(
            (call for call in self.calls if last is None or call[0].id > last[1]), None))
        self.session = self.new_session()

    def new_session(self):
        return CallReplay(ImmediateWorker(), self.load, epaper.FEATURE_SECONDS, state=self.state)

    def at(self, seconds, idle=True):
        item = self.session.update(seconds, self.base+seconds, idle=idle)
        if item is not None:
            self.session.shown(seconds)
            return item[0].id

    def test_order_dwell_exhaustion_restart_and_next_evening(self):
        self.assertIsNone(self.at(-1))
        self.load.assert_not_called()
        self.assertEqual([self.at(s) for s in (0, 294, 295, 299, 300)], [1,1,1,1,2])
        self.assertEqual(self.load.call_count, 2)
        self.assertEqual(json.loads(self.state.read_text())["after"][1], 1)
        self.session = self.new_session()
        self.assertEqual(self.at(310), 2)
        self.assertEqual(self.at(610), 3)
        self.assertIsNone(self.at(910))
        self.session = self.new_session()
        self.load.reset_mock()
        self.assertIsNone(self.at(18000))
        self.load.assert_not_called()
        self.assertEqual(self.at(86400), 1)
        self.load.assert_called_once_with(self.day+timedelta(days=1), None, self.base+86400)

    def test_interrupt_pauses_visible_time_and_extends_open_queue(self):
        self.calls = self.calls[:1]
        self.assertEqual(self.at(0), 1)
        self.assertEqual(self.at(295), 1)
        self.assertIsNone(self.at(296, idle=False))
        self.calls.append((Report(8, "Barred Owl", "brdowl", "20:05", detected_at=self.base+300), self.tile))
        self.assertIsNone(self.at(500, idle=False))
        self.assertEqual(self.at(596), 1)
        self.assertEqual(self.at(599), 1)
        self.assertEqual(self.at(600), 8)
        self.assertIsNone(self.at(900))

    def test_across_midnight_stops_partway_through_a_call_before_sunrise(self):
        dawn_limit = cutoff_epoch(self.day) - self.base
        self.assertEqual(self.at(14390), 1)
        self.assertEqual(self.at(14400), 1)
        self.assertEqual(self.at(14690), 2)
        self.assertEqual(self.at(14691, idle=False), None)
        self.assertEqual(self.at(dawn_limit-1), 2)
        self.assertIsNone(self.at(dawn_limit))
        self.assertIsNone(self.at(dawn_limit+60))
        for request in self.load.call_args_list:
            self.assertEqual(request.args[0], self.day)

    def test_empty_db_and_unfinished_plot_do_not_interrupt_live_display(self):
        self.calls.clear()
        self.assertIsNone(self.at(0))
        self.assertIsNone(self.at(300))
        self.load.assert_called_once()
        self.state.write_text("broken state")
        worker = Mock()
        future = worker.submit.return_value = Future()
        self.session = CallReplay(worker, self.load, 300, state=self.state)
        self.assertIsNone(self.at(0))
        self.assertIsNone(self.at(1, idle=False))
        self.assertTrue(future.cancelled())

    def test_busy_database_is_retried_without_advancing(self):
        self.load.side_effect = [sqlite3.OperationalError("busy"), self.calls[0]]
        with self.assertWarnsRegex(RuntimeWarning, "busy"):
            self.assertIsNone(self.at(0))
        self.assertIsNone(self.at(14))
        self.assertEqual(self.at(15), 1)
        self.assertEqual(self.load.call_count, 2)

    def test_real_plots_local_calendar_duplicate_species_and_tied_times(self):
        db = self.root/"observations.db"
        clips = self.root/"clips"
        clips.mkdir()
        for i, tone in enumerate((750, 3000)):
            with wave.open(str(clips/f"{i}.wav"), "wb") as out:
                out.setparams((1, 2, 16000, 0, "NONE", ""))
                out.writeframes((12000*np.sin(np.arange(32000)*tone*np.pi/8000)).astype("<i2").tobytes())
        (clips/"empty.wav").write_bytes(b"bad")
        (self.root/"outside.wav").write_bytes((clips/"0.wav").read_bytes())
        (clips/"escape.wav").symlink_to(self.root/"outside.wav")
        con = sqlite3.connect(db, isolation_level=None)
        self.addCleanup(con.close)
        con.executescript("""
            CREATE TABLE detections(id INTEGER PRIMARY KEY, label_id, detected_at, clip_name, begin_time);
            CREATE TABLE labels(id, scientific_name, label_type_id, taxonomic_class_id);
            CREATE TABLE label_types(id, name);
            CREATE TABLE taxonomic_classes(id, name);
            INSERT INTO label_types VALUES(1,'species'),(2,'human');
            INSERT INTO taxonomic_classes VALUES(1,'Aves'), (2,'Mammalia');
            INSERT INTO labels VALUES(1,'Cyanocitta cristata',1,1),(2,'Dog',1,1),(3,'Human vocal',1,1),
                (4,'Other',2,1),(5,'Other animal',1,2),(6,'Unknown species',1,NULL);
        """)
        start = int(datetime.combine(self.day, datetime.min.time()).timestamp())
        def save(species, second, clip):
            return con.execute("INSERT INTO detections(label_id,detected_at,clip_name,begin_time) VALUES(?,?,?,?)",
                               (species, start+second, clip, (start+second-1)*1000)).lastrowid
        for species in (2,3,4,5):
            save(species, 0, "0.wav")
        save(1,-1,"0.wav")
        save(1,86400,"0.wav")
        last = save(6,86399,"1.wav")
        first = save(1,0,"0.wav")
        for clip in ["empty.wav", "", "escape.wav", "../outside.wav"]+["absent.wav"]*32:
            save(1,60,clip)
        second = save(1,38040,"1.wav")
        third = save(1,38040,"0.wav")
        names = {"Cyanocitta cristata": ("Blue Jay", "blujay")}
        load = partial(station.next_recording,db,names,clips,self.day)
        results, after = [], None
        while item := load(after,start+90000):
            report, tile = item
            after = (report.detected_at,report.id)
            results.append((report.id,report.clock,report.code,tile.tobytes()))
            self.assertEqual(report.call_offset,1)
            self.assertLessEqual(len(results),4)
        self.assertEqual([r[:3] for r in results], [(first,"00:00","blujay"),(second,"10:34","blujay"),
                                                   (third,"10:34","blujay"),(last,"23:59","")])
        self.assertNotEqual(results[0][-1],results[1][-1])
        self.assertEqual(results[0][-1],results[2][-1])
        self.assertIsNone(load((start+38040,third),self.base))

    def test_renderer_keeps_call_footer_while_clock_advances_and_returns_to_listening(self):
        sources = Mock(available=True, live=False)
        sources.update.return_value = None
        tick = 0
        def advance(_):
            nonlocal tick
            tick += 1
            if tick > 906:
                raise KeyboardInterrupt
        sources.wait.side_effect = advance
        panel, frames = epaper.VirtualPanel(), []
        def present(body, **options):
            shown = panel.present(body, **options)
            if shown is not None and (not frames or frames[-1][2] != shown):
                frames.append((tick, options["page"], shown))
        with patch("epaper.time.monotonic", side_effect=lambda: tick), \
             patch("epaper.time.time", side_effect=lambda: self.base+tick), \
             patch("epaper.time.localtime", side_effect=lambda: time.gmtime(20*3600+tick)), \
             patch("epaper.horizontal_mode", return_value=False), self.assertRaises(KeyboardInterrupt):
            epaper.render_station(present,lambda:None,sources,replay=self.session)
        self.assertEqual(frames, [(5+300*i,"replay",epaper_layout.render_replay(*call))
                                  for i,call in enumerate(self.calls)] +
                                 [(905,"normal",epaper_layout.render(updated="20:15"))])

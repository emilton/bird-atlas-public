from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import station_reset, detector_settings, station_mode
import portal_presence


class PauseTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.detector = root / '.bird-atlas-detector.lock'
        self.capture = root / 'live-capture.lock'
        self.now = 0
        self.leases = portal_presence.Leases(root / 'live-presence.json',
                                             clock=lambda: self.now, boot=lambda: 'test-boot')
        stack.enter_context(patch.object(Path, 'home', return_value=root))
        stack.enter_context(patch.object(portal_presence, 'live_state_path', return_value=self.leases.path))
        stack.enter_context(patch.object(portal_presence, 'Leases', return_value=self.leases))
        stack.enter_context(patch.object(portal_presence, 'wake_controller'))
        stack.enter_context(patch.object(station_reset.subprocess, 'run', return_value=SimpleNamespace(returncode=0)))
        stack.enter_context(patch.object(station_reset.subprocess, 'check_output', return_value='inactive'))

    def take_lock(self, path):
        with path.open('a') as file:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_reset_holds_both_locks_beyond_pause_expiry_and_releases_on_interrupt(self):
        with self.assertRaises(InterruptedError):
            with station_reset.paused_recorder():
                self.assertTrue(self.leases.read()['paused'])
                self.now += portal_presence.LEASE_SECONDS * 2
                self.assertFalse(self.leases.read()['paused'])
                for path in (self.detector, self.capture):
                    with self.assertRaises(BlockingIOError):
                        self.take_lock(path)
                raise InterruptedError('storage unavailable')
        self.take_lock(self.detector)
        self.take_lock(self.capture)

    def test_busy_detector_prevents_reset_and_releases_pause_and_capture(self):
        with self.detector.open('a') as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            with self.assertRaisesRegex(RuntimeError, 'detector is still in use'):
                with station_reset.paused_recorder():
                    self.fail('entered reset while detector busy')
        self.assertFalse(self.leases.read()['paused'])
        self.take_lock(self.capture)

    def test_listener_in_another_worker_prevents_reset(self):
        with self.capture.open('a') as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            with self.assertRaisesRegex(ValueError, 'Stop live listening'):
                with station_reset.paused_recorder():
                    self.fail('entered reset while live listener active')
        self.assertFalse(self.leases.read()['paused'])

class ResetTests(unittest.TestCase):
    def assert_store_rejection_preserves_history(self, root, clips, exception, patcher=None):
        database=root/'observations.db'
        with sqlite3.connect(database) as db:
            db.executescript('CREATE TABLE detections(id INTEGER); INSERT INTO detections VALUES(1);')
        if patcher is None:
            with self.assertRaises(exception):station_reset.clear_data(database,clips)
        else:
            with patcher,self.assertRaises(exception):station_reset.clear_data(database,clips)
        with sqlite3.connect(database) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM detections').fetchone()[0],1)

    def test_symlink_recording_store_is_rejected_before_history_is_cleared(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);actual=root/'actual';actual.mkdir();(actual/'saved.wav').write_bytes(b'saved')
            clips=root/'clips';clips.symlink_to(actual,target_is_directory=True)
            self.assert_store_rejection_preserves_history(root,clips,ValueError)
            self.assertEqual((actual/'saved.wav').read_bytes(),b'saved')

    def test_non_directory_recording_store_is_rejected_before_history_is_cleared(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);clips=root/'clips';clips.write_bytes(b'unexpected file')
            self.assert_store_rejection_preserves_history(root,clips,ValueError)
            self.assertEqual(clips.read_bytes(),b'unexpected file')

    def test_unwritable_recording_store_is_rejected_before_history_is_cleared(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);clips=root/'clips';clips.mkdir();(clips/'saved.wav').write_bytes(b'saved')
            self.assert_store_rejection_preserves_history(root,clips,PermissionError,
                patch.object(station_reset.os,'access',return_value=False))
            self.assertEqual((clips/'saved.wav').read_bytes(),b'saved')

    def test_read_only_recording_store_is_rejected_before_history_is_cleared(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);clips=root/'clips';clips.mkdir();(clips/'saved.wav').write_bytes(b'saved')
            self.assert_store_rejection_preserves_history(root,clips,OSError,
                patch.object(station_reset.os,'statvfs',return_value=SimpleNamespace(f_flag=os.ST_RDONLY)))
            self.assertEqual((clips/'saved.wav').read_bytes(),b'saved')

    def test_observations_and_clips_clear_but_schema_and_catalog_remain(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);db=root/'observations.db';clips=root/'clips';clips.mkdir();(clips/'saved.wav').write_bytes(b'recording')
            with sqlite3.connect(db) as con:
                con.executescript("""CREATE TABLE migration_states(id INTEGER PRIMARY KEY,state TEXT); INSERT INTO migration_states VALUES(1,'completed'); CREATE TABLE app_metadata(key TEXT PRIMARY KEY,value TEXT); INSERT INTO app_metadata VALUES('schema','v2'); CREATE TABLE labels(id INTEGER PRIMARY KEY); INSERT INTO labels VALUES(1); CREATE TABLE detections(id INTEGER PRIMARY KEY,label_id REFERENCES labels(id)); INSERT INTO detections VALUES(1,1); CREATE TABLE detection_comments(id INTEGER, detection_id REFERENCES detections(id)); INSERT INTO detection_comments VALUES(1,1);""")
            station_reset.clear_data(db,clips)
            with sqlite3.connect(db) as con:
                self.assertEqual(con.execute('SELECT count(*) FROM detections').fetchone()[0],0)
                self.assertEqual(con.execute('SELECT count(*) FROM detection_comments').fetchone()[0],0)
                self.assertEqual(con.execute('SELECT count(*) FROM labels').fetchone()[0],1)
                self.assertEqual(con.execute('SELECT state FROM migration_states').fetchone()[0],'completed')
                self.assertEqual(con.execute("SELECT value FROM app_metadata WHERE key='schema'").fetchone()[0],'v2')
            self.assertFalse(list(clips.iterdir()))
    def test_preferences_restore_eighty_percent_and_preserve_credentials(self):
        with tempfile.TemporaryDirectory() as temp:
            config=Path(temp);detector=config/'detector.json';mode=config/'station-mode.json'
            (config/'settings-password.scrypt').write_text('private verifier')
            detector.write_text(json.dumps({'history':[1],'threshold':.1}))
            (config/'display.json').write_text('{"horizontal":true}')
            with patch.object(detector_settings,'location',return_value=detector),patch.object(station_mode,'location',return_value=mode):
                self.assertTrue(station_reset.preferences(embedded=True)['reset'])
            self.assertEqual(json.loads(detector.read_text()),{**detector_settings.profile(),'history':[]})
            self.assertEqual(json.loads(mode.read_text()),{'embedded':True,'microphone':'primary'})
            self.assertEqual(json.loads((config/'display.json').read_text()), {'horizontal':False})
            self.assertEqual((config/'settings-password.scrypt').read_text(),'private verifier')
    def test_password_required_even_on_trusted_link_and_wrong_origin_denied(self):
        from unittest.mock import Mock
        h=Mock();h.local_host.return_value=True;h.headers={'Host':'garden.local','Origin':'http://garden.local'}
        with patch.object(detector_settings,'password_authorization',return_value=(401,'Password required')) as auth:
            station_reset.post(h);auth.assert_called_once_with(h.headers,required=True)
            self.assertEqual(h.send.call_args.args[0],401)
        h.headers['Origin']='http://elsewhere';station_reset.post(h);h.send_error.assert_called_with(403)
if __name__=='__main__':unittest.main()

from email.message import Message
from io import BytesIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import auto_capture
import capture_settings
from portal_priority import MicrophoneSelection


class CaptureSettingsTests(unittest.TestCase):
    def request(self, value, tag=None):
        body = json.dumps(value).encode()
        h = Mock(headers=Message(), rfile=BytesIO(body))
        h.headers['Host'] = 'garden.local'; h.headers['Origin'] = 'http://garden.local'
        h.headers['Content-Type'] = 'application/json'; h.headers['Content-Length'] = str(len(body))
        if tag: h.headers['If-Match'] = tag
        h.local_host.return_value = True
        h.trusted_settings_link.return_value = True
        return h

    def test_save_persists_selection_rejects_stale_or_disconnected_choices_and_preserves_other_settings(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict('os.environ', XDG_CONFIG_HOME=temp):
            dest = auto_capture.preference(); dest.parent.mkdir(parents=True)
            detector = dest.with_name('detector.json'); detector.write_text('{"threshold":0.85}')
            identifier = 'a' * 16
            h = self.request({'microphone':identifier}, capture_settings.revision(capture_settings.read()))
            with patch.object(auto_capture, 'available', return_value=[SimpleNamespace(id=identifier)]):
                capture_settings.post(h)
            self.assertEqual(h.send.call_args.args[0], 200)
            self.assertEqual(auto_capture.selection(), identifier)
            conflict = self.request({'microphone':'automatic'}, '"stale"')
            capture_settings.post(conflict)
            self.assertEqual(conflict.send.call_args.args[0], 412)
            unplugged = self.request({'microphone':'b' * 16})
            with patch.object(auto_capture, 'available', return_value=[]): capture_settings.post(unplugged)
            self.assertEqual(unplugged.send.call_args.args[0], 400)
            self.assertEqual(auto_capture.selection(), identifier)
            self.assertEqual(detector.read_text(), '{"threshold":0.85}')

    def test_selection_applies_after_a_pause_and_never_starts_an_operator_stopped_recorder(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp); path = home / '.config/bird-atlas/microphone.json'; path.parent.mkdir(parents=True)
            recorder = Mock(); recorder.snapshot.return_value = {'ActiveState':'active','UnitFileState':'enabled'}
            selection = MicrophoneSelection(recorder, home)
            path.write_text('{"microphone":"aaaaaaaaaaaaaaaa"}')
            selection.tick(True); recorder.restart.assert_not_called()
            selection.tick(False); recorder.restart.assert_called_once()
            recorder.reset_mock(); recorder.snapshot.return_value = {'ActiveState':'inactive','UnitFileState':'enabled'}
            path.write_text('{"microphone":"automatic"}'); selection.tick(False)
            recorder.restart.assert_not_called(); recorder.start.assert_not_called()

    def test_cross_origin_and_unauthenticated_saves_never_write(self):
        h = self.request({'microphone':'automatic'}); h.headers.replace_header('Origin', 'http://other.local')
        capture_settings.post(h); h.send_error.assert_called_once_with(403)
        h = self.request({'microphone':'automatic'}); h.trusted_settings_link.return_value = False
        with patch('detector_settings.password_authorization', return_value=(401,'Password required')):
            capture_settings.post(h)
        self.assertEqual(h.send.call_args.args[0], 401)


if __name__ == '__main__': unittest.main()

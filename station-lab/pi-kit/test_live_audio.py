"""Native listening must own its pause and release capture before recognition resumes."""
import base64
from contextlib import contextmanager
from email.message import Message
from io import BytesIO
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import detector_settings
import live_audio
from portal_presence import Leases


class NativeLiveTests(unittest.TestCase):
    def test_single_capture_renews_its_lease_and_releases_every_resource(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'live.json'
            leases = Leases(path, boot=lambda: 'test')
            player = Mock(stdout=BytesIO(b'pcm'))
            player.poll.return_value = None
            selected = SimpleNamespace(card='Device', device=0)
            with patch.object(live_audio, 'TICKETS', {'ticket': float('inf'), 'other': float('inf')}), \
                    patch.object(live_audio, 'ACTIVE', {}), patch.object(live_audio, 'live_state_path', return_value=path), \
                    patch.object(live_audio, 'Leases', return_value=leases), \
                    patch.object(live_audio.subprocess, 'run', return_value=SimpleNamespace(returncode=0)), \
                    patch.object(live_audio.subprocess, 'check_output', return_value='inactive\n'), \
                    patch.object(live_audio.subprocess, 'Popen', return_value=player) as spawn, \
                    patch.object(live_audio, 'discover', return_value=selected):
                with live_audio.microphone('ticket') as (stopped, stream, renew):
                    self.assertTrue(leases.read()['paused'])
                    self.assertEqual(stream.read(), b'pcm')
                    renew()
                    self.assertEqual(leases.read()['active_clients'], 1)
                    with self.assertRaisesRegex(ValueError, 'already has a live listener'):
                        with live_audio.microphone('other'):
                            self.fail('second capture opened')
                    self.assertTrue(leases.read()['paused'])
                    spawn.assert_called_once()
                self.assertFalse(leases.read()['paused'])
                self.assertEqual(live_audio.ACTIVE, {})
                player.terminate.assert_called_once()
                self.assertTrue(player.stdout.closed)

    def test_unavailable_controller_never_opens_audio_and_clears_the_lease(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'live.json'
            leases = Leases(path, boot=lambda: 'test')
            with patch.object(live_audio, 'TICKETS', {'ticket': float('inf')}), \
                    patch.object(live_audio, 'ACTIVE', {}), patch.object(live_audio, 'live_state_path', return_value=path), \
                    patch.object(live_audio, 'Leases', return_value=leases), \
                    patch.object(live_audio.subprocess, 'run', return_value=SimpleNamespace(returncode=3)), \
                    patch.object(live_audio.subprocess, 'Popen') as spawn:
                with self.assertRaisesRegex(ValueError, 'controller is unavailable'):
                    with live_audio.microphone('ticket'):
                        pass
                spawn.assert_not_called()
                self.assertFalse(leases.read()['paused'])
                self.assertEqual(live_audio.ACTIVE, {})

    def test_stream_waits_without_repeating_the_previous_pcm_packet(self):
        @contextmanager
        def microphone(token):
            yield stopped, stream, Mock()
        stopped = Mock(); stopped.is_set.side_effect = [False, False, False]
        stream = Mock(); stream.read.side_effect = [b'ab', b'cd', b'']
        request = Mock(path='/api/live/live/' + 't' * 32, wfile=BytesIO())
        with patch.object(live_audio, 'microphone', microphone), \
                patch.object(live_audio.select, 'select', side_effect=[([stream], [], []), ([], [], []), ([stream], [], []), ([stream], [], [])]):
            live_audio.get(request)
        self.assertEqual(request.wfile.getvalue(), b'abcd')

    @unittest.skipUnless(hasattr(hashlib, 'scrypt'), 'requires OpenSSL scrypt')
    def test_settings_and_live_controls_share_one_private_verifier(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(detector_settings, 'location', return_value=Path(temp) / 'detector.json'):
            self.assertEqual(detector_settings.password_authorization({}, required=True)[0], 503)
            salt = b's' * 16
            digest = hashlib.scrypt(b'test password', salt=salt, n=16384, r=8, p=1, dklen=32)
            (Path(temp) / 'settings-password.scrypt').write_text(salt.hex() + ':' + digest.hex())
            self.assertEqual(detector_settings.password_authorization({})[0], 401)
            headers = {'X-Bird-Atlas-Password': base64.b64encode(b'test password').decode()}
            self.assertIsNone(detector_settings.password_authorization(headers, required=True))
            headers['X-Bird-Atlas-Password'] = 'invalid'
            self.assertEqual(detector_settings.password_authorization(headers, required=True)[0], 401)


if __name__ == '__main__':
    unittest.main()

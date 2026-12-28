"""The public kit must never assign a shared password or overwrite a saved profile."""
import hashlib
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import detector_settings
import image_defaults


class StationDefaultsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        config = patch.dict(os.environ, {'XDG_CONFIG_HOME': temporary.name})
        config.start()
        self.addCleanup(config.stop)
        self.directory = detector_settings.location().parent

    def test_fresh_station_persists_80_percent_and_embedded_mode(self):
        result = image_defaults.station()
        self.assertEqual(result['detector.json']['threshold'], .80)
        self.assertEqual(result['station-mode.json'], {'embedded': True, 'microphone': 'primary'})
        for name in result:
            self.assertEqual((self.directory / name).stat().st_mode & 0o777, 0o600)

    def test_station_initialization_retains_explicit_saved_settings(self):
        previous = image_defaults.station()
        previous['detector.json']['threshold'] = .85
        previous['station-mode.json']['embedded'] = False
        for name, value in previous.items():
            (self.directory / name).write_text(json.dumps(value))
        self.assertEqual(image_defaults.station(), previous)

    @unittest.skipUnless(hasattr(hashlib, 'scrypt'), 'requires OpenSSL scrypt')
    def test_website_uses_owner_password_and_preserves_it_on_upgrade(self):
        password = 'an example for the test'
        with patch.object(detector_settings, 'getpass', return_value=password) as ask:
            access = image_defaults.web()
            self.assertEqual(ask.call_count, 2)
            saved = {name: (access / name).read_bytes() for name in ('password.scrypt', 'check-token')}
            self.assertNotIn(password.encode(), saved['password.scrypt'])
            self.assertTrue((access / 'password.scrypt').samefile(self.directory / 'settings-password.scrypt'))
            image_defaults.web()
            self.assertEqual(ask.call_count, 2)
            for name, data in saved.items():
                self.assertEqual((access / name).read_bytes(), data)
                self.assertEqual((access / name).stat().st_mode & 0o777, 0o600)

    @unittest.skipUnless(hasattr(hashlib, 'scrypt'), 'requires OpenSSL scrypt')
    def test_no_default_access_if_password_confirmation_fails(self):
        with patch.object(detector_settings, 'getpass', side_effect=['first', 'different']):
            with self.assertRaises(SystemExit):
                image_defaults.web()
        self.assertFalse((self.directory / 'settings-password.scrypt').exists())
        self.assertFalse((self.directory / 'web-access').exists())


if __name__ == '__main__':
    unittest.main()

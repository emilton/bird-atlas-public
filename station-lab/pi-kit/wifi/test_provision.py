"""Check per-station setup credentials without requiring a Wi-Fi adapter or QR library."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import provision


class ProvisionTests(unittest.TestCase):
    def test_first_setup_is_unique_and_reprinting_keeps_the_existing_key(self):
        with tempfile.TemporaryDirectory() as directory:
            passwords = []
            for name in ('one', 'two'):
                data = Path(directory) / name
                private = data / 'device.json'
                with patch.object(provision, 'DATA', data), patch.object(provision, 'PRIVATE', private):
                    keys = provision.credentials()
                    self.assertEqual(provision.credentials(), keys)
                    self.assertEqual(private.stat().st_mode & 0o777, 0o600)
                    self.assertRegex(keys['password'], r'^[A-Za-z0-9]{20}$')
                    passwords.append(keys['password'])
            self.assertNotEqual(*passwords)


if __name__ == '__main__':
    unittest.main()

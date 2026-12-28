"""Keep USB maintenance addresses out of the webpage hostname on fresh installs."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from avahi_policy import configure, deny_usb


class PolicyTests(unittest.TestCase):
    def test_default_policy_adds_only_usb_exclusion(self):
        source = '[server]\nuse-ipv4=yes\nuse-ipv6=yes\n[publish]\npublish-addresses=yes\n'
        result = deny_usb(source)
        self.assertIn('deny-interfaces=usb0\n', result)
        self.assertTrue(result.endswith(source.split('[server]\n')[1]))

    def test_existing_exclusions_and_allowlist_are_preserved(self):
        source = '[server]\nallow-interfaces=wlan0,eth0\ndeny-interfaces=docker0,eth1\n'
        self.assertEqual(deny_usb(source), source.replace('docker0,eth1', 'docker0,eth1,usb0'))

    def test_existing_usb_policy_is_byte_identical(self):
        source = '[server]\nallow-interfaces=wlan0,eth0\n deny-interfaces = docker0, usb0\n'
        self.assertEqual(deny_usb(source), source)

    def test_other_sections_comments_and_values_are_unchanged(self):
        source = ('# system customizations\n[server]\n#deny-interfaces=eth0\n'
                  'use-ipv6=yes\n[publish]\ndeny-interfaces=eth9\npublish-workstation=yes\n')
        result = deny_usb(source)
        self.assertIn('#deny-interfaces=eth0\nuse-ipv6=yes\n', result)
        self.assertTrue(result.endswith('[publish]\ndeny-interfaces=eth9\npublish-workstation=yes\n'))

    def test_missing_server_section_is_added(self):
        source = '[publish]\npublish-workstation=yes'
        self.assertEqual(deny_usb(source), source + '\n\n[server]\ndeny-interfaces=usb0\n')

    def test_header_without_newline_remains_valid(self):
        self.assertIn('[server]\n', deny_usb('[server]'))
        self.assertIn('\ndeny-interfaces=usb0\n', deny_usb('[server]'))

    def test_ambiguous_duplicate_policies_or_sections_are_rejected(self):
        for source in ('[server]\ndeny-interfaces=eth0\ndeny-interfaces=eth1\n',
                       '[server]\nuse-ipv4=yes\n[server]\n'):
            with self.subTest(source=source), self.assertRaises(ValueError):
                deny_usb(source)

    def test_install_is_atomic_preserves_mode_and_restarts_only_when_changed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'avahi.conf'
            path.write_text('[server]\nuse-ipv6=yes\n')
            path.chmod(0o640)
            old_inode = path.stat().st_ino
            seen = []
            self.assertTrue(configure(path, restart=lambda: seen.append(path.read_text())))
            self.assertNotEqual(path.stat().st_ino, old_inode)
            self.assertEqual(path.stat().st_mode & 0o777, 0o640)
            self.assertIn('deny-interfaces=usb0', seen[0])
            self.assertFalse(configure(path, restart=lambda: seen.append(path.read_text())))
            self.assertEqual(len(seen), 1)

    def test_failed_restart_restores_original_config_before_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'avahi.conf'
            original = '[server]\ndeny-interfaces=docker0\n[publish]\npublish-addresses=yes\n'
            path.write_text(original)
            seen = []
            def restart():
                seen.append(path.read_text())
                if len(seen) == 1:
                    raise RuntimeError('deliberate daemon failure')
            with self.assertRaisesRegex(RuntimeError, 'deliberate daemon failure'):
                configure(path, restart=restart)
            self.assertEqual(seen[1], original)
            self.assertEqual(path.read_text(), original)

    def test_invalid_config_is_untouched_and_daemon_is_not_restarted(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'avahi.conf'
            original = '[server]\ndeny-interfaces=a\ndeny-interfaces=b\n'
            path.write_text(original)
            restart = Mock()
            with self.assertRaises(ValueError):
                configure(path, restart=restart)
            self.assertEqual(path.read_text(), original)
            restart.assert_not_called()


if __name__ == '__main__':
    unittest.main()

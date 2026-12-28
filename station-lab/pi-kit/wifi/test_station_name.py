"""Station naming preserves unrelated hosts entries and rolls back failed changes."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import station_name


class StationNameTests(unittest.TestCase):
    def test_names_accept_local_suffix_and_reject_invalid_or_reserved_values(self):
        self.assertEqual(station_name.validate(' Garden.local '), 'garden')
        for value in ['', '-bird', 'bird-', 'bird.local.evil', 'a' * 64, 'localhost', 'two words', 'bird\nname', None]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                station_name.validate(value)

    def test_hosts_update_preserves_ipv6_comments_and_unrelated_aliases(self):
        before = '127.0.0.1 localhost\n127.0.1.1 old old.local printer # station\n::1 localhost ip6-localhost\n'
        after = station_name.hosts_text(before, 'old', 'garden')
        self.assertIn('127.0.1.1\tgarden\tprinter\t# station', after)
        self.assertIn('127.0.0.1 localhost\n', after)
        self.assertIn('::1 localhost ip6-localhost\n', after)
        self.assertEqual(station_name.hosts_text('127.0.0.1 localhost\n', 'old', 'garden'),
                         '127.0.0.1 localhost\n127.0.1.1\tgarden\n')

    def test_failed_hostname_change_restores_hosts_and_old_hostname(self):
        with tempfile.TemporaryDirectory() as temp:
            hosts = Path(temp) / 'hosts'
            original = '127.0.1.1 old\n'
            hosts.write_text(original)
            with patch.object(station_name.socket, 'gethostname', return_value='old'), \
                    patch.object(station_name.subprocess, 'run', side_effect=[subprocess.CalledProcessError(1, 'hostnamectl'), None]) as run:
                with self.assertRaises(subprocess.CalledProcessError):
                    station_name.rename('garden', hosts=hosts)
            self.assertEqual(hosts.read_text(), original)
            self.assertEqual(run.call_args.args[0], ['hostnamectl', 'set-hostname', 'old'])

    def test_saving_current_name_does_not_modify_system(self):
        with patch.object(station_name.socket, 'gethostname', return_value='garden'), \
                patch.object(station_name.subprocess, 'run') as run:
            self.assertEqual(station_name.rename('garden.local', hosts=Path('/unavailable')), 'garden')
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()

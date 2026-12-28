"""A live lease wakes the existing safe recorder handoff without polling delay."""
import os
from pathlib import Path
import select
import tempfile
import unittest
from unittest.mock import patch

import portal_presence
import portal_priority


class WakeTests(unittest.TestCase):
    def test_live_lease_wakes_controller_and_socket_is_private_and_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'wake.sock'
            lease = Path(directory) / 'live.json'
            with patch.object(portal_presence, 'wake_path', return_value=path), \
                    patch.object(portal_presence, 'live_state_path', return_value=lease):
                with portal_priority.wake_socket('test', os.getuid()) as listener:
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                    self.assertFalse(select.select([listener], [], [], 0)[0])
                    state = portal_presence.Leases(lease, boot=lambda: 'boot')
                    state.change('a' * 32, True, True)
                    self.assertTrue(select.select([listener], [], [], 0)[0])
                    portal_priority.wait_for_lease(listener, 0)
                    self.assertFalse(select.select([listener], [], [], 0)[0])
                    self.assertTrue(state.read()['paused'])
                    state.change('a' * 32, False, True)
                    self.assertTrue(select.select([listener], [], [], 0)[0])
                    self.assertFalse(state.read()['paused'])
                self.assertFalse(path.exists())

    def test_old_controller_without_socket_keeps_valid_lease(self):
        with tempfile.TemporaryDirectory() as directory:
            lease = Path(directory) / 'live.json'
            with patch.object(portal_presence, 'wake_path', return_value=Path(directory) / 'absent'), \
                    patch.object(portal_presence, 'live_state_path', return_value=lease):
                state = portal_presence.Leases(lease, boot=lambda: 'boot')
                state.change('a' * 32, True, True)
                self.assertTrue(state.read()['paused'])


if __name__ == '__main__':
    unittest.main()

"""Exercise the actual manager loop without disrupting an active fallback hotspot."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_support import dbus
import manager
from network import AP_ID, AP_IP


class Finished(Exception):
    pass


class ManagerRecoveryTests(unittest.TestCase):
    def run_station(self, saved, router_returns, *, manual_join=None, clients=None, stop_at=200,
                    request_on_poll=False, restore_fails=False, request_during_stop=False,
                    shared_setup=False, initial_ap=False):
        clock = [0]
        radio = Mock()
        radio.homes.return_value = [(Mock(), {})] if saved else []
        if callable(clients):
            radio.setup_clients.side_effect = lambda: clients(clock[0])
        else:
            radio.setup_clients.return_value = clients
        radio.attempt_times = []
        radio.nearby.return_value = []
        current = [AP_ID, AP_IP] if initial_ap else ['', '']
        radio.shared_setup_active = shared_setup
        radio.active.side_effect = lambda: tuple(current)
        ap = radio.setup_profile.return_value
        def activate(profile, timeout):
            self.assertIs(profile, ap)
            if restore_fails and radio.activate.call_count > 1:
                current[:] = ['', '']
                return False
            current[:] = [AP_ID, AP_IP]
            radio.shared_setup_active = False  # The chosen canonical profile is manual.
            return True
        radio.activate.side_effect = activate
        def reconnect(attempt, timeout):
            radio.attempt_times.append(clock[0])
            clock[0] += 2
            if router_returns and clock[0] >= 120:
                current[:] = ['Bird Atlas home', '192.168.10.20']
                return True
            current[:] = ['', '']
            return False
        radio.reconnect.side_effect = reconnect
        def join(ssid, password, hidden):
            current[:] = ['Bird Atlas home', '192.168.10.20'] if manual_join else ['', '']
            return manual_join
        radio.join.side_effect = join
        requested = False
        polled = False
        def tick(*args):
            nonlocal requested, polled
            if args[-1] != 0:
                clock[0] += 3
            if clock[0] > stop_at:
                raise Finished()
            if request_on_poll and args[-1] == 0:
                polled = True
            queue_ready = polled if request_during_stop else (not request_on_poll or polled)
            if manual_join is not None and not requested and clock[0] >= 90 and queue_ready:
                return (args[0], [], [])
            return ([], [], [])
        listener = Mock()
        listener.__enter__ = Mock(return_value=listener)
        listener.__exit__ = Mock(return_value=False)
        connection = Mock()
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        connection.makefile.return_value.readline.return_value = json.dumps({
            'op':'join', 'local':True, 'ssid':'Requested router', 'password':'test-router-pass', 'hidden':True,
        }).encode() + b'\n'
        def accept():
            nonlocal requested
            requested = True
            return connection, None
        listener.accept.side_effect = accept
        with tempfile.TemporaryDirectory() as directory:
            private = Path(directory)/'device.json'
            private.write_text(json.dumps({'password':'test-only-pass','owner':'test-only-code'}))
            with patch.object(manager,'PRIVATE',private), patch.object(manager,'STATE',Path(directory)/'status.json'), \
                 patch.object(manager,'SOCKET',Mock()), patch.object(manager,'Radio',return_value=radio), \
                 patch.object(manager.socket,'socket',return_value=listener), patch.object(manager.os,'chown'), \
                 patch.object(manager.grp,'getgrnam',return_value=Mock(gr_gid=123)), \
                 patch.object(manager.time,'monotonic',side_effect=lambda:clock[0]), \
                 patch.object(manager.select,'select',side_effect=tick), patch.object(manager.subprocess,'Popen') as dhcp:
                dhcp.return_value.poll.return_value=None
                def dhcp_stopped(*args, **kwargs):
                    nonlocal polled
                    if request_during_stop:
                        polled = True
                dhcp.return_value.wait.side_effect = dhcp_stopped
                with self.assertRaises(Finished):
                    manager.serve('test-account')
                state=json.loads((Path(directory)/'status.json').read_text())
                radio.dhcp_start_count = dhcp.call_count
        return radio, state

    def test_returning_saved_router_does_not_interrupt_hotspot(self):
        radio, state = self.run_station(True, True)
        radio.reconnect.assert_not_called()
        self.assertEqual(radio.activate.call_count,1)
        self.assertEqual(state['mode'],'hotspot')
        self.assertEqual(state['address'],AP_IP)

    def test_unavailable_saved_router_does_not_interrupt_hotspot(self):
        radio, state = self.run_station(True, False)
        radio.reconnect.assert_not_called()
        self.assertEqual(radio.activate.call_count,1)
        self.assertEqual(state['mode'],'hotspot')
        self.assertEqual(state['address'],AP_IP)

    def test_no_saved_wifi_never_tears_down_offline_hotspot(self):
        radio, state = self.run_station(False, False)
        radio.reconnect.assert_not_called()
        self.assertEqual(radio.activate.call_count,1)
        self.assertEqual(state['mode'],'hotspot')

    def test_requested_home_join_still_leaves_the_hotspot(self):
        radio, state = self.run_station(True, False, manual_join=True)
        radio.join.assert_called_once_with('Requested router', 'test-router-pass', True)
        radio.reconnect.assert_not_called()
        self.assertEqual(state['mode'], 'home')
        self.assertEqual(state['address'], '192.168.10.20')

    def test_failed_requested_join_restores_hotspot_and_stays_there(self):
        radio, state = self.run_station(True, False, manual_join=False)
        radio.join.assert_called_once_with('Requested router', 'test-router-pass', True)
        radio.reconnect.assert_not_called()
        self.assertEqual(radio.activate.call_count, 2)
        self.assertEqual(state['mode'], 'hotspot')
        self.assertEqual(state['address'], AP_IP)
        self.assertIn('Couldn’t join', state['message'])


if __name__ == '__main__':
    unittest.main()

import subprocess
import unittest
from unittest.mock import Mock, patch

import ap_clients
from recovery import HomeRetry
import test_manager as harness


class ClientProbeTests(unittest.TestCase):
    def test_empty_real_dump_is_zero(self):
        self.assertEqual(ap_clients.parse_stations(''), 0)

    def test_actual_station_headers_are_counted(self):
        self.assertEqual(ap_clients.parse_stations(
            'Station 02:00:00:00:00:01 (on wlan0)\n\tinactive time:\t100 ms\n'
            'Station 02:00:00:00:00:02 (on wlan0)\n\tsignal:\t-50 dBm\n'), 2)

    def test_malformed_wrong_interface_or_truncated_data_is_unknown(self):
        for raw in ('permission denied', 'Station nonsense (on wlan0)',
                    'Station 02:00:00:00:00:01 (on wlan1)', '\tsignal: -50 dBm', 'x' * 262145):
            with self.subTest(raw=raw[:30]):
                self.assertIsNone(ap_clients.parse_stations(raw))

    def test_mode_must_be_exactly_one_ap(self):
        for raw in ('', '\ttype managed\n', '\ttype AP\n\ttype managed\n',
                    'Interface wlan1\n\ttype AP\n', '\ttype AP\n'):
            self.assertFalse(ap_clients.parse_info(raw))
        self.assertTrue(ap_clients.parse_info('Interface wlan0\n\ttype AP\n'))

    def test_missing_failed_and_timed_out_iw_are_unknown(self):
        for error in (FileNotFoundError(), subprocess.CalledProcessError(1, 'iw'),
                      subprocess.TimeoutExpired('iw', 2)):
            with patch.object(ap_clients.subprocess, 'run', side_effect=error):
                self.assertIsNone(ap_clients.associated())

    def test_unknown_mode_does_not_query_associations(self):
        with patch.object(ap_clients.subprocess, 'run', return_value=Mock(stdout='type managed')) as run:
            self.assertIsNone(ap_clients.associated())
            self.assertEqual(run.call_count, 1)


class RetryPolicyTests(unittest.TestCase):
    def test_saved_profile_requires_both_grace_intervals(self):
        policy = HomeRetry()
        self.assertFalse(policy.ready(0, 'hotspot', has_home=True, clients=0))
        self.assertFalse(policy.ready(119, 'hotspot', has_home=True, clients=0))
        self.assertTrue(policy.ready(120, 'hotspot', has_home=True, clients=0))

    def test_fresh_station_and_unknown_client_count_never_retry(self):
        for saved, clients in ((False, 0), (True, None), (True, False), (True, -1), (True, 1)):
            policy = HomeRetry()
            for now in (0, 120, 3600, 86400):
                self.assertFalse(policy.ready(now, 'hotspot', has_home=saved, clients=clients))

    def test_client_and_pending_request_restart_empty_grace(self):
        for guard in ({'clients': 1}, {'clients': 0, 'pending': True}, {'clients': None}):
            policy = HomeRetry()
            policy.ready(0, 'hotspot', has_home=True, clients=0)
            policy.ready(150, 'hotspot', has_home=True, **guard)
            self.assertFalse(policy.ready(151, 'hotspot', has_home=True, clients=0))
            self.assertFalse(policy.ready(210, 'hotspot', has_home=True, clients=0))
            self.assertTrue(policy.ready(211, 'hotspot', has_home=True, clients=0))

    def test_attempts_are_at_least_five_minutes_apart(self):
        policy = HomeRetry()
        policy.ready(0, 'hotspot', has_home=True, clients=0)
        self.assertTrue(policy.ready(120, 'hotspot', has_home=True, clients=0))
        policy.attempted(125)
        policy.ready(126, 'hotspot', has_home=True, clients=0)
        self.assertFalse(policy.ready(424, 'hotspot', has_home=True, clients=0))
        self.assertTrue(policy.ready(425, 'hotspot', has_home=True, clients=0))

    def test_leaving_ap_restarts_ap_grace(self):
        policy = HomeRetry()
        policy.ready(0, 'hotspot', has_home=True, clients=0)
        self.assertFalse(policy.ready(200, 'home', has_home=True, clients=0))
        self.assertFalse(policy.ready(300, 'hotspot', has_home=True, clients=0))
        self.assertFalse(policy.ready(419, 'hotspot', has_home=True, clients=0))
        self.assertTrue(policy.ready(420, 'hotspot', has_home=True, clients=0))


class AutomaticManagerTests(unittest.TestCase):
    run_station = harness.ManagerRecoveryTests.run_station
    def test_returning_router_rejoins_only_after_idle_grace(self):
        radio, state = self.run_station(True, True, clients=0, stop_at=250)
        radio.reconnect.assert_called_once_with(0, 42)
        self.assertGreaterEqual(radio.attempt_times[0], 170)
        self.assertEqual(state['mode'], 'home')

    def test_unavailable_router_restores_setup_between_bounded_attempts(self):
        radio, state = self.run_station(True, False, clients=0, stop_at=700)
        self.assertEqual(radio.reconnect.call_count, 2)
        self.assertGreaterEqual(radio.attempt_times[1] - radio.attempt_times[0], 300)
        self.assertEqual(radio.activate.call_count, 3)
        self.assertEqual(state['mode'], 'hotspot')
        self.assertIn('between retries', state['message'])

    def test_associated_setup_client_blocks_retry(self):
        radio, state = self.run_station(True, True, clients=1, stop_at=700)
        radio.reconnect.assert_not_called()
        self.assertEqual(state['mode'], 'hotspot')

    def test_immediate_second_association_check_can_abort_retry(self):
        seen = [0]
        def clients(now):
            if now >= 170:
                seen[0] += 1
                return 0 if seen[0] == 1 else 1
            return 0
        radio, state = self.run_station(True, True, clients=clients, stop_at=250)
        radio.reconnect.assert_not_called()
        self.assertEqual(state['mode'], 'hotspot')

    def test_unknown_second_association_check_can_abort_retry(self):
        seen = [0]
        def clients(now):
            if now >= 170:
                seen[0] += 1
                return 0 if seen[0] == 1 else False
            return 0
        radio, state = self.run_station(True, True, clients=clients, stop_at=250)
        radio.reconnect.assert_not_called()
        self.assertEqual(state['mode'], 'hotspot')

    def test_fresh_setup_does_not_even_probe_clients(self):
        radio, state = self.run_station(False, False, clients=0, stop_at=700)
        radio.setup_clients.assert_not_called()
        radio.reconnect.assert_not_called()
        self.assertEqual(state['mode'], 'hotspot')

    def test_queued_setup_request_wins_before_automatic_activation(self):
        radio, state = self.run_station(True, True, clients=0, manual_join=True,
                                        request_on_poll=True, stop_at=250)
        radio.reconnect.assert_not_called()
        radio.join.assert_called_once_with('Requested router', 'test-router-pass', True)
        self.assertEqual(state['mode'], 'home')

    def test_queued_join_is_served_before_an_optional_iw_probe(self):
        observed = []
        def clients(now):
            observed.append(now)
            return 0
        radio, state = self.run_station(True, True, clients=clients, manual_join=True, stop_at=250)
        self.assertTrue(observed)
        self.assertTrue(all(now < 90 for now in observed))
        radio.reconnect.assert_not_called()
        self.assertEqual(state['mode'], 'home')

    def test_join_arriving_while_dhcp_stops_aborts_retry_and_restarts_dhcp(self):
        radio, state = self.run_station(True, True, clients=0, manual_join=True,
                                        request_during_stop=True, stop_at=250)
        radio.reconnect.assert_not_called()
        radio.join.assert_called_once_with('Requested router', 'test-router-pass', True)
        self.assertGreaterEqual(radio.dhcp_start_count, 2)
        self.assertEqual(state['mode'], 'home')

    def test_failed_ap_restore_never_claims_it_is_available(self):
        radio, state = self.run_station(True, False, clients=0, restore_fails=True, stop_at=220)
        radio.reconnect.assert_called_once()
        self.assertEqual(state['mode'], 'waiting')
        self.assertIn('Restoring setup Wi-Fi', state['message'])
        self.assertNotIn('is available', state['message'])

    def test_existing_shared_ap_does_not_launch_competing_dhcp(self):
        radio, state = self.run_station(True, False, clients=1, initial_ap=True,
                                        shared_setup=True, stop_at=250)
        self.assertEqual(radio.dhcp_start_count, 0)
        radio.activate.assert_not_called()
        self.assertEqual(state['mode'], 'hotspot')

    def test_failed_shared_ap_retry_restores_canonical_manual_dhcp(self):
        radio, state = self.run_station(True, False, clients=0, initial_ap=True,
                                        shared_setup=True, stop_at=250)
        radio.reconnect.assert_called_once_with(0, 42)
        self.assertEqual(radio.activate.call_count, 1)
        self.assertEqual(radio.dhcp_start_count, 1)
        self.assertEqual(state['mode'], 'hotspot')

    def test_client_abort_on_shared_ap_does_not_start_competing_dhcp(self):
        seen = [0]
        def clients(now):
            if now >= 120:
                seen[0] += 1
                return 0 if seen[0] == 1 else 1
            return 0
        radio, state = self.run_station(True, False, clients=clients, initial_ap=True,
                                        shared_setup=True, stop_at=250)
        radio.reconnect.assert_not_called()
        radio.activate.assert_not_called()
        self.assertEqual(radio.dhcp_start_count, 0)
        self.assertEqual(state['mode'], 'hotspot')


if __name__ == '__main__':
    unittest.main()

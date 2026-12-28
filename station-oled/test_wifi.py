"""Exercise radio transitions using iw output, without a wireless adapter."""
import unittest
import subprocess
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import patch

from wifi import WifiStatus, networkmanager_state, read_wifi, watch_wifi


CLIENT = b"phy#0\n\tInterface wlan0\n\t\tssid Oak Lane\n\t\ttype managed\n"
HOTSPOT = b"\tInterface ap0\n\t\tssid BirdAtlas\n\t\ttype AP\n"
LINK = b"Connected to 00:00:00:00:00:01 (on wlan0)\n"
UUID = b'567a0fe1-f557-46d1-903f-667791267a31'


class WifiTests(unittest.TestCase):
    def setUp(self):
        hostname = patch('wifi.socket.gethostname', return_value='garden')
        hostname.start()
        self.addCleanup(hostname.stop)

    def test_client_station_address_and_strength(self):
        link = LINK + b"\tSSID: Caf\\xc3\\xa9_2:5G\n\tsignal: -64 dBm\n"
        with patch("wifi.iw", side_effect=[CLIENT, link]):
            status = read_wifi()
        self.assertEqual((status.ssid, status.label, status.bars), ("Café_2:5G", "garden.local", 3))

    def test_connection_without_signal_stats(self):
        with patch("wifi.iw", side_effect=[CLIENT, LINK]):
            self.assertEqual(read_wifi(), WifiStatus("client", "Oak Lane"))

    def test_hosting_takes_priority_even_with_another_interface(self):
        with patch("wifi.iw", side_effect=[CLIENT + HOTSPOT]):
            status = read_wifi()
            self.assertEqual((status.label, status.bars), ("garden.local", 4))

    def test_disconnected_or_unstarted_ap_is_not_local(self):
        inactive = b"\tInterface ap0\n\t\ttype AP\n"
        unnamed = b"\tUnnamed/non-netdev interface\n\t\tssid Other\n\t\ttype P2P-device\n"
        with patch("wifi.iw", side_effect=[CLIENT + inactive + unnamed, b"Not connected.\n", b"Not connected.\n"]), \
             patch('wifi.networkmanager_state', return_value=(30, '')):
            self.assertEqual(read_wifi().label, "No WiFi")

    def test_starting_radio_is_unknown_not_disconnected(self):
        for inventory in (b'', b'phy#0\n'):
            with patch('wifi.iw', return_value=inventory):
                self.assertEqual(read_wifi().mode, 'unknown')

    def test_association_in_progress_is_not_reported_as_no_wifi(self):
        for state in (40, 50, 70, 90, 100):
            with patch('wifi.iw', side_effect=[CLIENT, b'Not connected.\n']), \
                 patch('wifi.networkmanager_state', return_value=(state, '')):
                self.assertEqual(read_wifi(), WifiStatus('connecting'))
        with patch('wifi.iw', side_effect=[CLIENT, b'']), \
             patch('wifi.networkmanager_state', return_value=(None, '')):
            self.assertEqual(read_wifi().mode, 'unknown')

    def test_active_hotspot_with_managed_driver_or_missing_ssid(self):
        for inventory in (b'phy#0\n\tInterface wlan0\n\t\ttype managed\n',
                          b'phy#0\n\tInterface wlan0\n\t\ttype AP\n'):
            replies = [SimpleNamespace(returncode=0, stdout=b'100 (connected)\n' + UUID + b'\n'),
                       SimpleNamespace(returncode=0, stdout=b'ap\n')]
            with patch('wifi.iw', side_effect=[inventory, b'Not connected.\n']), \
                 patch('wifi.subprocess.run', side_effect=replies) as command:
                status = read_wifi()
            self.assertEqual((status.mode, status.label, status.bars), ('hotspot', 'garden.local', 4))
            self.assertEqual(command.call_args.args[0][-2:], ['uuid', UUID])

    def test_active_hotspot_when_link_query_is_unavailable(self):
        with patch('wifi.iw', side_effect=[CLIENT, None]), \
             patch('wifi.networkmanager_state', return_value=(100, 'ap')):
            self.assertEqual(read_wifi(), WifiStatus('hotspot'))

    def test_inactive_ap_profile_is_not_reported_as_hosting(self):
        for state in (30, 50, 110):
            reply = SimpleNamespace(returncode=0, stdout=str(state).encode() + b'\n' + UUID + b'\n')
            with patch('wifi.subprocess.run', return_value=reply) as command:
                self.assertEqual(networkmanager_state(b'wlan0'), (state, ''))
                command.assert_called_once()

    def test_connected_client_profile_is_not_reported_as_hosting(self):
        replies = [SimpleNamespace(returncode=0, stdout=b'100 (connected)\n' + UUID + b'\n'),
                   SimpleNamespace(returncode=0, stdout=b'infrastructure\n')]
        with patch('wifi.subprocess.run', side_effect=replies):
            self.assertEqual(networkmanager_state(b'wlan0'), (100, ''))

    def test_unavailable_networkmanager_cannot_falsely_disconnect_a_hotspot(self):
        for failure in (FileNotFoundError(), subprocess.TimeoutExpired('nmcli', 1)):
            with patch('wifi.iw', side_effect=[CLIENT, b'Not connected.\n']), \
                 patch('wifi.subprocess.run', side_effect=failure):
                self.assertEqual(read_wifi().mode, 'unknown')

    def test_first_sample_starts_before_any_footer_request(self):
        started, release = Event(), Event()
        def sample():
            started.set()
            release.wait(1)
            return WifiStatus('client', 'Oak Lane', -64)
        with patch('wifi.read_wifi', side_effect=sample) as reader:
            with watch_wifi() as current:
                self.assertTrue(started.wait(1))
                self.assertEqual(current(), WifiStatus('checking'))
                release.set()
                deadline = monotonic() + 1
                while current().mode != 'client' and monotonic() < deadline:
                    sleep(.005)
                self.assertEqual(current().label, 'garden.local')
                self.assertEqual(reader.call_count, 1)

    def test_unavailable_tool(self):
        with patch("wifi.iw", return_value=None):
            self.assertEqual(read_wifi().mode, "unknown")

    def test_levels(self):
        levels = [WifiStatus("client", "Oak Lane", n).bars for n in (None, -90, -80, -70, -60)]
        self.assertEqual(levels, [0, 1, 2, 3, 4])


if __name__ == "__main__":
    unittest.main()

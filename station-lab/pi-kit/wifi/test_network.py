"""Regression cases for fallback activation when the station radio disappears."""
import unittest
from unittest.mock import Mock, patch

from test_support import dbus
from network import NM, Radio
import network


class ActivationTests(unittest.TestCase):
    def setUp(self):
        self.radio = Radio.__new__(Radio)
        self.radio.device = "/device"
        self.radio.property = Mock()
        self.radio.manager = Mock()
        self.profile = Mock(object_path="/profile")

    def test_disabled_radio_waits(self):
        self.radio.property.return_value = 20
        self.assertFalse(self.radio.activate(self.profile, 1))
        self.radio.manager.ActivateConnection.assert_not_called()

    def test_disabled_during_activation_waits(self):
        self.radio.property.side_effect = [30, 20]
        self.radio.manager.ActivateConnection.side_effect = dbus.DBusException(name=NM + ".UnknownConnection")
        self.assertFalse(self.radio.activate(self.profile, 1))

    def test_missing_profile_on_available_radio_is_reported(self):
        self.radio.property.return_value = 30
        self.radio.manager.ActivateConnection.side_effect = dbus.DBusException(name=NM + ".UnknownConnection")
        with self.assertRaises(dbus.DBusException):
            self.radio.activate(self.profile, 1)

    def test_available_radio_activates(self):
        self.radio.property.side_effect = [30, 2]
        self.radio.address = Mock(return_value="192.168.4.1")
        self.assertTrue(self.radio.activate(self.profile, 1))
        self.radio.manager.ActivateConnection.assert_called_once_with("/profile", "/device", "/")


class SavedHomeTests(unittest.TestCase):
    def test_individualized_device_key_replaces_a_cloned_hotspot_profile_key(self):
        radio = Radio.__new__(Radio)
        profile = Mock()
        values = {'connection':{'id':network.AP_ID,'type':'802-11-wireless'},
                  '802-11-wireless':{'mode':'ap','ssid':b'BirdAtlas'},
                  '802-11-wireless-security':{'psk':'old-template-key'}}
        radio.profiles = Mock(return_value=[(profile,values)])
        self.assertIs(radio.setup_profile('new-device-password'),profile)
        self.assertEqual(profile.Update.call_args.args[0]['802-11-wireless-security']['psk'],'new-device-password')
        self.assertFalse(profile.Update.call_args.args[0]['connection']['autoconnect'])

    def test_only_enabled_client_profiles_on_this_radio_are_retried(self):
        radio = Radio.__new__(Radio)
        def entry(name, **connection):
            return Mock(object_path=name), {'connection': {'id':name, 'type':'802-11-wireless', **connection},
                                           '802-11-wireless': {'mode':'infrastructure'}}
        older = entry('older', timestamp=1)
        latest = entry('latest', timestamp=10)
        preferred = entry('preferred', **{'autoconnect-priority':20})
        radio.profiles = Mock(return_value=[older, entry('disabled', autoconnect=False),
                              entry('other-radio', **{'interface-name':'wlan1'}), latest, preferred,
                              (Mock(), {'connection':{'id':'setup','type':'802-11-wireless'}, '802-11-wireless':{'mode':'ap'}})])
        self.assertEqual([v['connection']['id'] for _, v in radio.homes()], ['preferred','latest','older'])

    def test_recovery_cycles_saved_networks_without_requiring_an_ap_scan(self):
        radio = Radio.__new__(Radio)
        first, second = Mock(), Mock()
        radio.homes = Mock(return_value=[(first, {}), (second, {})])
        radio.activate = Mock(return_value=True)
        for attempt, expected in [(0,first), (1,second), (2,first)]:
            self.assertTrue(radio.reconnect(attempt,25))
            radio.activate.assert_called_with(expected,25)
        radio.homes.return_value=[]
        self.assertFalse(radio.reconnect(0,25))


class ActiveRoleTests(unittest.TestCase):
    def radio(self, *, name='Legacy setup', mode=3, address=network.AP_IP,
              ssid=b'BirdAtlas', profile_mode='ap', ip_method='shared'):
        radio = Radio.__new__(Radio)
        radio.device = '/device'
        values = {('/device', 'Device', 'ActiveConnection'): '/active',
                  ('/active', 'Connection.Active', 'State'): 2,
                  ('/active', 'Connection.Active', 'Id'): name,
                  ('/device', 'Device.Wireless', 'Mode'): mode,
                  ('/active', 'Connection.Active', 'Connection'): '/profile'}
        radio.property = Mock(side_effect=lambda *key: values[key])
        radio.address = Mock(return_value=address)
        radio.profile = Mock()
        radio.profile.return_value.GetSettings.return_value = {
            '802-11-wireless': {'mode': profile_mode, 'ssid': ssid},
            'ipv4': {'method': ip_method}}
        return radio

    def test_legacy_named_birdatlas_ap_is_recognized_without_profile_changes(self):
        radio = self.radio()
        self.assertEqual(radio.active(), (network.AP_ID, network.AP_IP))
        self.assertIs(radio.shared_setup_active, True)
        radio.profile.return_value.Update.assert_not_called()
        radio.profile.return_value.GetSecrets.assert_not_called()

    def test_canonical_manual_setup_uses_own_dhcp(self):
        radio = self.radio(name=network.AP_ID, ip_method='manual')
        self.assertEqual(radio.active(), (network.AP_ID, network.AP_IP))
        self.assertIs(radio.shared_setup_active, False)

    def test_other_ssid_or_profile_mode_is_not_reclassified(self):
        for kwargs in ({'ssid': b'Other network'}, {'profile_mode': 'infrastructure'}):
            radio = self.radio(**kwargs)
            self.assertEqual(radio.active(), ('Legacy setup', network.AP_IP))
            self.assertIs(radio.shared_setup_active, False)

    def test_infrastructure_at_same_address_is_not_a_setup_ap(self):
        radio = self.radio(name='Saved home', mode=2)
        self.assertEqual(radio.active(), ('Saved home', network.AP_IP))
        self.assertIs(radio.shared_setup_active, False)
        radio.profile.assert_not_called()

    def test_other_address_does_not_probe_or_reclassify_profile(self):
        radio = self.radio(address='192.168.10.20')
        self.assertEqual(radio.active(), ('Legacy setup', '192.168.10.20'))
        radio.profile.assert_not_called()

    def test_absent_active_connection_clears_prior_shared_state(self):
        radio = self.radio()
        radio.shared_setup_active = True
        radio.property.return_value = '/'
        radio.property.side_effect = None
        self.assertEqual(radio.active(), ('', ''))
        self.assertIs(radio.shared_setup_active, False)


class NamingTests(unittest.TestCase):
    def setUp(self):
        self.radio = Radio.__new__(Radio)
        self.radio.bus = Mock()
        self.radio.address = Mock(return_value='192.0.2.20')
        self.server = Mock()

    def test_saving_current_system_name_refreshes_stale_avahi_name(self):
        with patch.object(network.socket, 'gethostname', return_value='garden'), \
                patch.object(network.dbus, 'Interface', return_value=self.server), \
                patch.object(network.station_name, 'rename') as rename:
            self.assertEqual(self.radio.rename('garden'), 'garden')
        rename.assert_called_once_with('garden')
        self.server.ResolveHostName.assert_not_called()
        self.server.SetHostName.assert_called_once_with('garden')

    def test_collision_never_changes_system_or_advertised_name(self):
        self.server.ResolveHostName.return_value = (-1, 0, 'garden.local', 0, '192.0.2.21', 0)
        with patch.object(network.socket, 'gethostname', return_value='old'), \
                patch.object(network.dbus, 'Interface', return_value=self.server), \
                patch.object(network.station_name, 'rename') as rename:
            with self.assertRaisesRegex(ValueError, 'already in use'):
                self.radio.rename('garden')
        rename.assert_not_called()
        self.server.SetHostName.assert_not_called()

    def test_already_advertised_name_is_a_successful_idempotent_save(self):
        self.server.SetHostName.side_effect = dbus.DBusException(name='org.freedesktop.Avahi.NoChangeError')
        with patch.object(network.socket, 'gethostname', return_value='garden'), \
                patch.object(network.dbus, 'Interface', return_value=self.server), \
                patch.object(network.station_name, 'rename') as rename:
            self.assertEqual(self.radio.rename('garden'), 'garden')
        rename.assert_called_once_with('garden')

    def test_failed_avahi_update_restores_previous_system_name(self):
        self.server.ResolveHostName.side_effect = dbus.DBusException(name='org.freedesktop.Avahi.TimeoutError')
        self.server.SetHostName.side_effect = dbus.DBusException(name='org.freedesktop.Avahi.Failure')
        with patch.object(network.socket, 'gethostname', return_value='old'), \
                patch.object(network.dbus, 'Interface', return_value=self.server), \
                patch.object(network.station_name, 'rename') as rename:
            with self.assertRaises(dbus.DBusException):
                self.radio.rename('garden')
        self.assertEqual([c.args[0] for c in rename.call_args_list], ['garden', 'old'])


if __name__ == "__main__":
    unittest.main()

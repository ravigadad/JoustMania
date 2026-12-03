import subprocess
import unittest
from unittest import mock

import network_manager


class RunTest(unittest.TestCase):
    @mock.patch.object(network_manager.subprocess, 'run')
    def test_returns_the_output_of_nmcli(self, run):
        run.return_value.stdout = 'fake output'
        self.assertEqual(network_manager.run('fake-argument', timeout=7), 'fake output')
        run.assert_called_once_with(['nmcli', 'fake-argument'], capture_output=True, text=True,
                                    check=True, timeout=7)


class TerseFieldsTest(unittest.TestCase):
    def test_splits_on_colons(self):
        self.assertEqual(network_manager.terse_fields('wlan0:wifi:connected'), ['wlan0', 'wifi', 'connected'])

    def test_keeps_escaped_colons_and_backslashes(self):
        self.assertEqual(network_manager.terse_fields(r'cafe\:guest:back\\slash'), ['cafe:guest', 'back\\slash'])

    def test_keeps_empty_fields(self):
        self.assertEqual(network_manager.terse_fields('eth0:unavailable:'), ['eth0', 'unavailable', ''])


class ActiveConnectionTest(unittest.TestCase):
    @mock.patch.object(network_manager, 'run')
    def test_returns_the_connection_on_the_device(self, run):
        run.return_value = 'lo:connected (externally):lo\nfake-device:connected:fake-profile\n'
        self.assertEqual(network_manager.active_connection('fake-device'), 'fake-profile')
        run.assert_called_once_with('-t', '-f', 'DEVICE,STATE,CONNECTION', 'device')

    @mock.patch.object(network_manager, 'run', return_value='fake-device:connecting:fake-profile\n')
    def test_is_none_while_the_device_is_not_connected(self, run):
        self.assertIsNone(network_manager.active_connection('fake-device'))

    @mock.patch.object(network_manager, 'run', return_value='other-device:connected:fake-profile\n')
    def test_is_none_when_the_device_is_missing(self, run):
        self.assertIsNone(network_manager.active_connection('fake-device'))


class ProfileExistsTest(unittest.TestCase):
    @mock.patch.object(network_manager, 'run', return_value='fake-other\nfake-profile\n')
    def test_finds_a_saved_profile(self, run):
        self.assertTrue(network_manager.profile_exists('fake-profile'))
        run.assert_called_once_with('-t', '-f', 'NAME', 'connection', 'show')

    @mock.patch.object(network_manager, 'run', return_value='fake-other\n')
    def test_is_false_for_a_missing_profile(self, run):
        self.assertFalse(network_manager.profile_exists('fake-profile'))


class SavedWifiNetworksTest(unittest.TestCase):
    @mock.patch.object(network_manager, 'wifi_ssid', side_effect=lambda name: name + '-ssid')
    @mock.patch.object(network_manager, 'run')
    def test_lists_wifi_profiles_that_connect_automatically(self, run, wifi_ssid):
        run.return_value = ('fake-home:802-11-wireless:yes:5\n'
                            'fake-manual:802-11-wireless:no:0\n'
                            'fake-wired:802-3-ethernet:yes:0\n')
        self.assertEqual(network_manager.saved_wifi_networks(),
                         [network_manager.SavedNetwork('fake-home', 'fake-home-ssid', 5)])
        run.assert_called_once_with('-t', '-f', 'NAME,TYPE,AUTOCONNECT,AUTOCONNECT-PRIORITY', 'connection', 'show')


class WifiSsidTest(unittest.TestCase):
    @mock.patch.object(network_manager, 'run', return_value='cafe\\:guest\n')
    def test_returns_the_unescaped_ssid(self, run):
        self.assertEqual(network_manager.wifi_ssid('fake-profile'), 'cafe:guest')
        run.assert_called_once_with('-g', '802-11-wireless.ssid', 'connection', 'show', 'fake-profile')


class VisibleSsidsTest(unittest.TestCase):
    @mock.patch.object(network_manager.time, 'sleep')
    @mock.patch.object(network_manager, 'run')
    def test_rescans_then_lists_the_ssids_in_range(self, run, sleep):
        run.side_effect = ['', 'fake-one\n\nfake-two\nfake-one\n']
        manager = mock.Mock()
        manager.attach_mock(run, 'run')
        manager.attach_mock(sleep, 'sleep')
        self.assertEqual(network_manager.visible_ssids('fake-device'), {'fake-one', 'fake-two'})
        self.assertEqual(manager.mock_calls, [
            mock.call.run('device', 'wifi', 'rescan', 'ifname', 'fake-device'),
            mock.call.sleep(network_manager.SCAN_SECONDS),
            mock.call.run('-t', '-f', 'SSID', 'device', 'wifi', 'list', 'ifname', 'fake-device', '--rescan', 'no'),
        ])


class ProfileCommandsTest(unittest.TestCase):
    @mock.patch.object(network_manager, 'run')
    def test_create_hotspot(self, run):
        network_manager.create_hotspot('fake-device', 'fake-profile', 'fake-ssid', 'fake-password')
        run.assert_called_once_with('-w', '20', 'device', 'wifi', 'hotspot', 'ifname', 'fake-device',
                                    'con-name', 'fake-profile', 'ssid', 'fake-ssid', 'password', 'fake-password')

    @mock.patch.object(network_manager, 'run')
    def test_activate(self, run):
        network_manager.activate('fake-profile', wait_seconds=45)
        run.assert_called_once_with('-w', '45', 'connection', 'up', 'fake-profile', timeout=75)

    @mock.patch.object(network_manager, 'run')
    def test_modify(self, run):
        network_manager.modify('fake-profile', {'fake.one': 'a', 'fake.two': 'b'})
        run.assert_called_once_with('connection', 'modify', 'fake-profile', 'fake.one', 'a', 'fake.two', 'b')

    @mock.patch.object(network_manager, 'run')
    def test_delete(self, run):
        network_manager.delete('fake-profile')
        run.assert_called_once_with('-w', '20', 'connection', 'delete', 'fake-profile')


if __name__ == '__main__':
    unittest.main()

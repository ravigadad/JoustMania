import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import hotspot_fallback
from hotspot_fallback import Timers
from network_manager import SavedNetwork


class ScratchDirectoryTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)


class StartHotspotTest(unittest.TestCase):
    def setUp(self):
        self.manager = mock.Mock()
        for name in ('install_dns_override',):
            patcher = mock.patch.object(hotspot_fallback, name)
            self.manager.attach_mock(patcher.start(), name)
            self.addCleanup(patcher.stop)
        for name in ('profile_exists', 'activate', 'create_hotspot', 'modify'):
            patcher = mock.patch.object(hotspot_fallback.network_manager, name)
            self.manager.attach_mock(patcher.start(), name)
            self.addCleanup(patcher.stop)

    def test_activates_an_existing_profile_and_turns_off_its_autoconnect(self):
        self.manager.profile_exists.return_value = True
        hotspot_fallback.start_hotspot()
        self.assertEqual(self.manager.mock_calls, [
            mock.call.install_dns_override(),
            mock.call.profile_exists('Hotspot'),
            mock.call.activate('Hotspot'),
            mock.call.modify('Hotspot', {'connection.autoconnect': 'no',
                                         '802-11-wireless.powersave': '2',
                                         '802-11-wireless.wake-on-wlan': '2'}),
        ])

    def test_creates_the_profile_when_it_is_missing(self):
        self.manager.profile_exists.return_value = False
        hotspot_fallback.start_hotspot()
        self.manager.create_hotspot.assert_called_once_with('wlan0', 'Hotspot', 'JoustMania', 'joustpass')
        self.manager.activate.assert_not_called()
        self.manager.modify.assert_called_once()


class StopHotspotTest(unittest.TestCase):
    @mock.patch.object(hotspot_fallback, 'remove_dns_override')
    @mock.patch.object(hotspot_fallback.network_manager, 'delete')
    @mock.patch.object(hotspot_fallback.network_manager, 'profile_exists', return_value=True)
    def test_deletes_the_profile_and_the_dns_override(self, profile_exists, delete, remove_dns_override):
        hotspot_fallback.stop_hotspot()
        profile_exists.assert_called_once_with('Hotspot')
        delete.assert_called_once_with('Hotspot')
        remove_dns_override.assert_called_once_with()

    @mock.patch.object(hotspot_fallback, 'remove_dns_override')
    @mock.patch.object(hotspot_fallback.network_manager, 'delete')
    @mock.patch.object(hotspot_fallback.network_manager, 'profile_exists', return_value=False)
    def test_skips_a_missing_profile(self, profile_exists, delete, remove_dns_override):
        hotspot_fallback.stop_hotspot()
        delete.assert_not_called()
        remove_dns_override.assert_called_once_with()


class DnsOverrideTest(ScratchDirectoryTest):
    def setUp(self):
        super().setUp()
        source = self.scratch / 'fake-source.conf'
        source.write_text('fake override\n')
        self.directory = self.scratch / 'fake-dnsmasq'
        for name, value in (('DNS_OVERRIDE_SOURCE', source), ('DNS_OVERRIDE_DIRECTORY', self.directory)):
            patcher = mock.patch.object(hotspot_fallback, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_install_copies_the_override_into_the_dnsmasq_directory(self):
        hotspot_fallback.install_dns_override()
        self.assertEqual((self.directory / 'fake-source.conf').read_text(), 'fake override\n')

    def test_remove_deletes_the_installed_override(self):
        hotspot_fallback.install_dns_override()
        hotspot_fallback.remove_dns_override()
        self.assertFalse((self.directory / 'fake-source.conf').exists())

    def test_remove_ignores_a_missing_override(self):
        hotspot_fallback.remove_dns_override()


class ManualRequestTest(ScratchDirectoryTest):
    def setUp(self):
        super().setUp()
        self.marker = self.scratch / 'fake-marker'
        for patcher in (mock.patch.object(hotspot_fallback, 'MANUAL_REQUEST_FILE', self.marker),
                        mock.patch('builtins.print')):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_requested_while_the_marker_exists(self):
        self.assertFalse(hotspot_fallback.manual_hotspot_requested())
        self.marker.touch()
        self.assertTrue(hotspot_fallback.manual_hotspot_requested())

    @mock.patch.object(hotspot_fallback, 'start_hotspot')
    def test_enable_records_the_request_after_the_hotspot_starts(self, start_hotspot):
        start_hotspot.side_effect = lambda: self.assertFalse(self.marker.exists())
        hotspot_fallback.enable()
        start_hotspot.assert_called_once_with()
        self.assertTrue(self.marker.exists())

    @mock.patch.object(hotspot_fallback, 'start_hotspot', side_effect=subprocess.CalledProcessError(1, 'nmcli'))
    def test_enable_records_nothing_when_the_hotspot_fails(self, start_hotspot):
        with self.assertRaises(subprocess.CalledProcessError):
            hotspot_fallback.enable()
        self.assertFalse(self.marker.exists())

    @mock.patch.object(hotspot_fallback, 'stop_hotspot')
    def test_disable_clears_the_request_before_stopping_the_hotspot(self, stop_hotspot):
        self.marker.touch()
        stop_hotspot.side_effect = lambda: self.assertFalse(self.marker.exists())
        hotspot_fallback.disable()
        stop_hotspot.assert_called_once_with()

    @mock.patch.object(hotspot_fallback, 'stop_hotspot')
    def test_disable_works_without_a_request(self, stop_hotspot):
        hotspot_fallback.disable()
        stop_hotspot.assert_called_once_with()


class FallbackWaitSecondsTest(ScratchDirectoryTest):
    def setUp(self):
        super().setUp()
        self.settings = self.scratch / 'fake-settings.yaml'
        patcher = mock.patch.object(hotspot_fallback, 'SETTINGS_PATH', self.settings)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_reads_the_wait_from_the_settings_file(self):
        self.settings.write_text('hotspot_fallback_wait_seconds: 180\nfake_other: 1\n')
        self.assertEqual(hotspot_fallback.fallback_wait_seconds(), 180)

    def test_uses_the_default_without_a_settings_file(self):
        self.assertEqual(hotspot_fallback.fallback_wait_seconds(), hotspot_fallback.DEFAULT_FALLBACK_WAIT_SECONDS)

    def test_uses_the_default_for_an_unreadable_file_or_value(self):
        for contents in ('fake_other: 1\n', '{unclosed\n', 'just text\n', '',
                         'hotspot_fallback_wait_seconds: -5\n', 'hotspot_fallback_wait_seconds: fake\n',
                         'hotspot_fallback_wait_seconds: true\n', 'hotspot_fallback_wait_seconds: null\n'):
            self.settings.write_text(contents)
            self.assertEqual(hotspot_fallback.fallback_wait_seconds(),
                             hotspot_fallback.DEFAULT_FALLBACK_WAIT_SECONDS, contents)


class NetworksInRangeTest(unittest.TestCase):
    def test_keeps_visible_networks_highest_priority_first(self):
        low = SavedNetwork('fake-low', 'fake-low-ssid', 0)
        high = SavedNetwork('fake-high', 'fake-high-ssid', 10)
        away = SavedNetwork('fake-away', 'fake-away-ssid', 20)
        self.assertEqual(hotspot_fallback.networks_in_range([low, away, high], {'fake-low-ssid', 'fake-high-ssid'}),
                         [high, low])

    def test_never_includes_the_hotspot_profile(self):
        hotspot = SavedNetwork('Hotspot', 'JoustMania', 0)
        self.assertEqual(hotspot_fallback.networks_in_range([hotspot], {'JoustMania'}), [])


class JoinTest(unittest.TestCase):
    @mock.patch.object(hotspot_fallback.network_manager, 'activate')
    def test_returns_true_when_the_network_connects(self, activate):
        self.assertTrue(hotspot_fallback.join(SavedNetwork('fake-home', 'fake-ssid', 0)))
        activate.assert_called_once_with('fake-home', wait_seconds=hotspot_fallback.JOIN_WAIT_SECONDS)

    @mock.patch.object(hotspot_fallback.network_manager, 'activate')
    def test_returns_false_when_the_network_fails_or_times_out(self, activate):
        for error in (subprocess.CalledProcessError(4, 'nmcli'), subprocess.TimeoutExpired('nmcli', 75)):
            activate.side_effect = error
            self.assertFalse(hotspot_fallback.join(SavedNetwork('fake-home', 'fake-ssid', 0)))


class ReturnToSavedNetworkTest(unittest.TestCase):
    def setUp(self):
        self.manager = mock.Mock()
        for target, name in ((hotspot_fallback.network_manager, 'saved_wifi_networks'),
                             (hotspot_fallback.network_manager, 'visible_ssids'),
                             (hotspot_fallback, 'networks_in_range'),
                             (hotspot_fallback, 'stop_hotspot'),
                             (hotspot_fallback, 'join'),
                             (hotspot_fallback, 'start_hotspot')):
            patcher = mock.patch.object(target, name)
            self.manager.attach_mock(patcher.start(), name)
            self.addCleanup(patcher.stop)
        self.manager.saved_wifi_networks.return_value = 'fake-saved'
        self.manager.visible_ssids.return_value = 'fake-visible'

    def test_stays_on_the_hotspot_when_no_saved_network_is_in_range(self):
        self.manager.networks_in_range.return_value = []
        hotspot_fallback.return_to_saved_network()
        self.assertEqual(self.manager.mock_calls, [
            mock.call.saved_wifi_networks(),
            mock.call.visible_ssids('wlan0'),
            mock.call.networks_in_range('fake-saved', 'fake-visible'),
        ])

    def test_joins_the_first_network_that_connects(self):
        first, second, third = (SavedNetwork(name, 'fake-ssid', 0) for name in ('fake-1', 'fake-2', 'fake-3'))
        self.manager.networks_in_range.return_value = [first, second, third]
        self.manager.join.side_effect = [False, True]
        hotspot_fallback.return_to_saved_network()
        self.assertEqual(self.manager.mock_calls[3:], [
            mock.call.stop_hotspot(),
            mock.call.join(first),
            mock.call.join(second),
        ])

    def test_restarts_the_hotspot_when_no_network_connects(self):
        first = SavedNetwork('fake-1', 'fake-ssid', 0)
        self.manager.networks_in_range.return_value = [first]
        self.manager.join.return_value = False
        hotspot_fallback.return_to_saved_network()
        self.assertEqual(self.manager.mock_calls[3:], [
            mock.call.stop_hotspot(),
            mock.call.join(first),
            mock.call.start_hotspot(),
        ])


class TickTest(unittest.TestCase):
    def setUp(self):
        self.stubs = {}
        for target, name in ((hotspot_fallback.network_manager, 'active_connection'),
                             (hotspot_fallback, 'manual_hotspot_requested'),
                             (hotspot_fallback, 'start_hotspot'),
                             (hotspot_fallback, 'return_to_saved_network'),
                             (hotspot_fallback, 'fallback_wait_seconds')):
            patcher = mock.patch.object(target, name)
            self.stubs[name] = patcher.start()
            self.addCleanup(patcher.stop)
        self.stubs['manual_hotspot_requested'].return_value = False
        self.stubs['fallback_wait_seconds'].return_value = 60

    def connection(self, name):
        self.stubs['active_connection'].return_value = name

    def test_starts_a_requested_hotspot_that_is_down(self):
        self.stubs['manual_hotspot_requested'].return_value = True
        self.connection(None)
        self.assertEqual(hotspot_fallback.tick(Timers(100, 200), 1000), Timers(1000, 1000))
        self.stubs['active_connection'].assert_called_once_with('wlan0')
        self.stubs['start_hotspot'].assert_called_once_with()

    def test_never_checks_for_saved_networks_on_a_requested_hotspot(self):
        self.stubs['manual_hotspot_requested'].return_value = True
        self.connection('Hotspot')
        self.assertEqual(hotspot_fallback.tick(Timers(0, 0), 1000), Timers(1000, 1000))
        self.stubs['start_hotspot'].assert_not_called()
        self.stubs['return_to_saved_network'].assert_not_called()

    def test_a_wifi_connection_resets_both_timers(self):
        self.connection('fake-home')
        self.assertEqual(hotspot_fallback.tick(Timers(0, 0), 1000), Timers(1000, 1000))
        self.stubs['start_hotspot'].assert_not_called()

    def test_waits_while_wifi_has_been_gone_for_less_than_the_wait(self):
        self.connection(None)
        timers = Timers(1000 - 60 + 1, 0)
        self.assertEqual(hotspot_fallback.tick(timers, 1000), timers)
        self.stubs['start_hotspot'].assert_not_called()

    def test_starts_the_hotspot_once_wifi_has_been_gone_for_the_wait(self):
        self.connection(None)
        timers = Timers(1000 - 60, 0)
        self.assertEqual(hotspot_fallback.tick(timers, 1000), Timers(1000, 1000))
        self.stubs['start_hotspot'].assert_called_once_with()

    def test_keeps_the_fallback_hotspot_until_the_next_check_is_due(self):
        self.connection('Hotspot')
        check_at = 1000 - hotspot_fallback.RETURN_CHECK_SECONDS + 1
        self.assertEqual(hotspot_fallback.tick(Timers(0, check_at), 1000), Timers(1000, check_at))
        self.stubs['return_to_saved_network'].assert_not_called()

    def test_checks_for_saved_networks_when_the_check_is_due(self):
        self.connection('Hotspot')
        timers = Timers(0, 1000 - hotspot_fallback.RETURN_CHECK_SECONDS)
        self.assertEqual(hotspot_fallback.tick(timers, 1000), Timers(1000, 1000))
        self.stubs['return_to_saved_network'].assert_called_once_with()


class TickSafelyTest(unittest.TestCase):
    @mock.patch.object(hotspot_fallback, 'tick', return_value='fake-timers')
    def test_returns_the_timers_from_the_tick(self, tick):
        self.assertEqual(hotspot_fallback.tick_safely('fake-old-timers', 1000), 'fake-timers')
        tick.assert_called_once_with('fake-old-timers', 1000)

    @mock.patch.object(hotspot_fallback, 'tick')
    def test_a_failed_tick_restarts_both_timers(self, tick):
        for error in (subprocess.CalledProcessError(1, 'nmcli'), subprocess.TimeoutExpired('nmcli', 60), OSError()):
            tick.side_effect = error
            with self.assertLogs(hotspot_fallback.logger, 'ERROR'):
                self.assertEqual(hotspot_fallback.tick_safely(Timers(0, 0), 1000), Timers(1000, 1000))


class StopWatching(Exception):
    pass


class WatchTest(unittest.TestCase):
    @mock.patch.object(hotspot_fallback.time, 'sleep', side_effect=[None, StopWatching])
    @mock.patch.object(hotspot_fallback.time, 'monotonic', side_effect=[10, 20, 30])
    @mock.patch.object(hotspot_fallback, 'tick_safely', side_effect=['fake-second', 'fake-third'])
    def test_ticks_every_poll_interval_passing_the_timers_along(self, tick_safely, monotonic, sleep):
        with self.assertRaises(StopWatching):
            hotspot_fallback.watch()
        self.assertEqual(tick_safely.call_args_list, [mock.call(Timers(10, 10), 20),
                                                      mock.call('fake-second', 30)])
        sleep.assert_called_with(hotspot_fallback.POLL_SECONDS)


class MainTest(unittest.TestCase):
    def test_runs_the_named_command(self):
        for command in ('enable', 'disable', 'watch'):
            with mock.patch.object(hotspot_fallback, command) as function:
                hotspot_fallback.main([command])
                function.assert_called_once_with()

    def test_rejects_an_unknown_command(self):
        with self.assertRaises(SystemExit), mock.patch('sys.stderr'):
            hotspot_fallback.main(['fake-command'])


if __name__ == '__main__':
    unittest.main()

"""Turn the JoustMania hotspot on and off, and start it when the Pi has no Wi-Fi.

`enable` and `disable` are what the web UI's hotspot button runs. A hotspot
turned on with `enable` stays on, across reboots, until `disable`.

`watch` runs as a systemd service, separate from JoustMania so that it keeps
working when the game is stopped. It starts the hotspot after wlan0 has gone
without a connection for the wait saved in the settings file. While that automatic hotspot is
up, it looks for saved networks every RETURN_CHECK_SECONDS and joins one it
sees. NetworkManager never leaves an active hotspot by itself, so without that
check the Pi would stay on its hotspot after the home network came back.
"""
from collections import namedtuple
import argparse
import logging
from pathlib import Path
import shutil
import subprocess
import time

import yaml

import network_manager
import settings_path

logger = logging.getLogger(__name__)

APP_DIR = Path(__file__).resolve().parent
MANUAL_REQUEST_FILE = APP_DIR / 'apfiles' / 'ap_active'
DNS_OVERRIDE_SOURCE = APP_DIR / 'apfiles' / 'joustmania.conf'
DNS_OVERRIDE_DIRECTORY = Path('/etc/NetworkManager/dnsmasq-shared.d')
SETTINGS_PATH = APP_DIR / settings_path.SETTINGS_FILE

WIFI_DEVICE = 'wlan0'
HOTSPOT_PROFILE = 'Hotspot'
HOTSPOT_SSID = 'JoustMania'
HOTSPOT_PASSWORD = 'joustpass'
# The service decides when the hotspot starts. If the profile connected
# automatically, NetworkManager could pick it over the home network at boot,
# because it breaks a priority tie in favor of the profile used most recently.
HOTSPOT_SETTINGS = {
    'connection.autoconnect': 'no',
    '802-11-wireless.powersave': '2',
    '802-11-wireless.wake-on-wlan': '2',
}

FALLBACK_WAIT_SETTING = 'hotspot_fallback_wait_seconds'
DEFAULT_FALLBACK_WAIT_SECONDS = 90
POLL_SECONDS = 5
RETURN_CHECK_SECONDS = 300
JOIN_WAIT_SECONDS = 45

# Seconds on the monotonic clock when wlan0 last had any connection, and when
# the service last checked for saved networks or wlan0 was last off the hotspot.
Timers = namedtuple('Timers', ['last_connected_at', 'last_return_check_at'])


def start_hotspot():
    install_dns_override()
    if network_manager.profile_exists(HOTSPOT_PROFILE):
        network_manager.activate(HOTSPOT_PROFILE)
    else:
        network_manager.create_hotspot(WIFI_DEVICE, HOTSPOT_PROFILE, HOTSPOT_SSID, HOTSPOT_PASSWORD)
    network_manager.modify(HOTSPOT_PROFILE, HOTSPOT_SETTINGS)


def stop_hotspot():
    if network_manager.profile_exists(HOTSPOT_PROFILE):
        network_manager.delete(HOTSPOT_PROFILE)
    remove_dns_override()


def install_dns_override():
    """Answers joust.mania with the Pi's hotspot address."""
    DNS_OVERRIDE_DIRECTORY.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(DNS_OVERRIDE_SOURCE, DNS_OVERRIDE_DIRECTORY / DNS_OVERRIDE_SOURCE.name)


def remove_dns_override():
    (DNS_OVERRIDE_DIRECTORY / DNS_OVERRIDE_SOURCE.name).unlink(missing_ok=True)


def manual_hotspot_requested():
    return MANUAL_REQUEST_FILE.exists()


def enable():
    start_hotspot()
    MANUAL_REQUEST_FILE.touch()
    print(f'Connect to {HOTSPOT_SSID} (password: {HOTSPOT_PASSWORD}), then open http://joust.mania')


def disable():
    MANUAL_REQUEST_FILE.unlink(missing_ok=True)
    stop_hotspot()
    print('Hotspot disabled. The Pi can reconnect to its saved Wi-Fi network.')


def fallback_wait_seconds():
    try:
        with open(SETTINGS_PATH) as settings_file:
            wait_seconds = yaml.safe_load(settings_file)[FALLBACK_WAIT_SETTING]
    except (OSError, yaml.YAMLError, KeyError, TypeError):
        return DEFAULT_FALLBACK_WAIT_SECONDS
    if type(wait_seconds) is not int or wait_seconds <= 0:
        return DEFAULT_FALLBACK_WAIT_SECONDS
    return wait_seconds


def networks_in_range(saved_networks, visible_ssids):
    in_range = [network for network in saved_networks
                if network.name != HOTSPOT_PROFILE and network.ssid in visible_ssids]
    return sorted(in_range, key=lambda network: network.priority, reverse=True)


def join(network):
    try:
        network_manager.activate(network.name, wait_seconds=JOIN_WAIT_SECONDS)
    except subprocess.SubprocessError as error:
        logger.warning('Could not join %s: %s', network.name, error)
        return False
    logger.info('Joined %s.', network.name)
    return True


def return_to_saved_network():
    candidates = networks_in_range(network_manager.saved_wifi_networks(),
                                   network_manager.visible_ssids(WIFI_DEVICE))
    if not candidates:
        logger.info('No saved Wi-Fi network is in range; keeping the hotspot.')
        return
    logger.info('Saved Wi-Fi networks in range: %s. Stopping the hotspot to join one.',
                ', '.join(network.name for network in candidates))
    stop_hotspot()
    if any(join(network) for network in candidates):
        return
    logger.warning('No saved Wi-Fi network connected; restarting the hotspot.')
    start_hotspot()


def tick(timers, now):
    connection = network_manager.active_connection(WIFI_DEVICE)
    if manual_hotspot_requested():
        if connection != HOTSPOT_PROFILE:
            logger.info('The hotspot was turned on by hand and is down; starting it.')
            start_hotspot()
        return Timers(now, now)
    if connection == HOTSPOT_PROFILE:
        if now - timers.last_return_check_at < RETURN_CHECK_SECONDS:
            return Timers(now, timers.last_return_check_at)
        return_to_saved_network()
        return Timers(now, now)
    if connection is not None:
        return Timers(now, now)
    wait_seconds = fallback_wait_seconds()
    if now - timers.last_connected_at < wait_seconds:
        return timers
    logger.info('No Wi-Fi connection for %d seconds; starting the hotspot.', wait_seconds)
    start_hotspot()
    return Timers(now, now)


def tick_safely(timers, now):
    """Restarting both timers after a failure spaces out the retries."""
    try:
        return tick(timers, now)
    except (subprocess.SubprocessError, OSError):
        logger.exception('Hotspot check failed.')
        return Timers(now, now)


def watch():
    started_at = time.monotonic()
    timers = Timers(started_at, started_at)
    while True:
        timers = tick_safely(timers, time.monotonic())
        time.sleep(POLL_SECONDS)


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('command', choices=['enable', 'disable', 'watch'])
    command = parser.parse_args(arguments).command
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    {'enable': enable, 'disable': disable, 'watch': watch}[command]()


if __name__ == '__main__':
    main()

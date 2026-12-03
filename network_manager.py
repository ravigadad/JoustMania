"""Query and change NetworkManager profiles through nmcli."""
from collections import namedtuple
import re
import subprocess
import time

# nmcli returns from a rescan request at once; the results arrive a few seconds later.
SCAN_SECONDS = 5

SavedNetwork = namedtuple('SavedNetwork', ['name', 'ssid', 'priority'])


def run(*arguments, timeout=60):
    return subprocess.run(['nmcli', *arguments], capture_output=True, text=True,
                          check=True, timeout=timeout).stdout


def terse_fields(line):
    """Splits a line of nmcli's terse output, which escapes colons and backslashes in values."""
    return [re.sub(r'\\(.)', r'\1', field) for field in re.split(r'(?<!\\):', line)]


def active_connection(device):
    for line in run('-t', '-f', 'DEVICE,STATE,CONNECTION', 'device').splitlines():
        name, state, connection = terse_fields(line)
        if name == device and state == 'connected':
            return connection
    return None


def profile_exists(name):
    return name in (terse_fields(line)[0] for line in run('-t', '-f', 'NAME', 'connection', 'show').splitlines())


def saved_wifi_networks():
    networks = []
    for line in run('-t', '-f', 'NAME,TYPE,AUTOCONNECT,AUTOCONNECT-PRIORITY', 'connection', 'show').splitlines():
        name, profile_type, autoconnect, priority = terse_fields(line)
        if profile_type == '802-11-wireless' and autoconnect == 'yes':
            networks.append(SavedNetwork(name, wifi_ssid(name), int(priority)))
    return networks


def wifi_ssid(name):
    return terse_fields(run('-g', '802-11-wireless.ssid', 'connection', 'show', name).rstrip('\n'))[0]


def visible_ssids(device):
    run('device', 'wifi', 'rescan', 'ifname', device)
    time.sleep(SCAN_SECONDS)
    listing = run('-t', '-f', 'SSID', 'device', 'wifi', 'list', 'ifname', device, '--rescan', 'no')
    return {terse_fields(line)[0] for line in listing.splitlines() if line}


def create_hotspot(device, name, ssid, password):
    run('-w', '20', 'device', 'wifi', 'hotspot', 'ifname', device, 'con-name', name,
        'ssid', ssid, 'password', password)


def activate(name, wait_seconds=20):
    run('-w', str(wait_seconds), 'connection', 'up', name, timeout=wait_seconds + 30)


def modify(name, settings):
    run('connection', 'modify', name, *(part for setting in settings.items() for part in setting))


def delete(name):
    run('-w', '20', 'connection', 'delete', name)

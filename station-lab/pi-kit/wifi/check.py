"""Read-only checks for the installed phone setup bundle; never changes network profiles."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from urllib.request import build_opener, ProxyHandler

HERE = Path(__file__).resolve().parent


def verify_files(root=HERE, unit_root=Path('/etc/systemd/system')):
    manifest = json.loads((root / 'source-manifest.json').read_text())
    checked = 0
    for name, expected in manifest['files'].items():
        if '/' in name or name == 'install.sh':
            continue  # Bundled OS dependencies and the invoking shell script.
        path = unit_root / name if name.endswith(('.service', '.socket')) else root / name
        if not path.is_file() or sha256(path.read_bytes()).hexdigest() != expected:
            raise RuntimeError('Installed Wi-Fi file differs from its bundle: ' + name)
        checked += 1
    return checked


def main():
    checked = verify_files()
    user = subprocess.check_output(['id', '-un'], text=True).strip()
    for unit in ('bird-atlas-wifi@' + user + '.service', 'bird-atlas-wlan@' + user + '.socket'):
        subprocess.run(['systemctl', 'is-active', '--quiet', unit], check=True)
    addresses = json.loads(subprocess.check_output(['ip', '-j', '-4', 'address', 'show', 'dev', 'wlan0'], text=True))
    address = next((a['local'] for device in addresses for a in device.get('addr_info', []) if a.get('scope') == 'global'), None)
    if not address:
        raise RuntimeError('The radio has no WLAN address yet; retry after startup or recovery.')
    client = build_opener(ProxyHandler({}))
    with client.open('http://' + address + '/api/wifi', timeout=10) as response:
        state = json.load(response)
    with client.open('http://' + address + '/setup', timeout=10) as response:
        if b'Use Bird Atlas now' not in response.read():
            raise RuntimeError('The welcome page was not served by the installed bundle.')
    print(json.dumps({'passed':True, 'files_verified':checked, 'mode':state['mode'],
                      'station_url':state['stationUrl'], 'phone_alerts_configured':bool(state.get('phoneAlertsUrl'))}))


if __name__ == '__main__':
    main()

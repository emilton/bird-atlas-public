"""Initialize Bird Atlas for the current Pi user without changing Linux accounts."""
import argparse
import json
import secrets

import detector_settings


def web():
    """Ask for a station password on first setup. Keep saved credentials on upgrades."""
    config = detector_settings.location().parent
    password = config / 'settings-password.scrypt'
    if not password.exists():
        detector_settings.set_password()
    access = config / 'web-access'
    access.mkdir(mode=0o700, exist_ok=True)
    link = access / 'password.scrypt'
    if not link.exists():
        link.symlink_to('../settings-password.scrypt')
    if not link.samefile(password):
        raise RuntimeError('Web access must use the station settings password.')
    token = access / 'check-token'
    if not token.exists():
        with token.open('xb') as stream:
            stream.write(secrets.token_hex(32).encode())
        token.chmod(0o600)
    return access


def station():
    """Initialize only missing profiles, retaining existing mode and detector choices."""
    config = detector_settings.location().parent
    config.mkdir(mode=0o700, parents=True, exist_ok=True)
    defaults = {'detector.json': detector_settings.profile(),
                'station-mode.json': {'embedded': True, 'microphone': 'primary'}}
    for name, value in defaults.items():
        try:
            with (config / name).open('x') as output:
                json.dump(value, output)
                output.write('\n')
            (config / name).chmod(0o600)
        except FileExistsError:
            pass
    return {name: json.loads((config / name).read_text()) for name in defaults}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--configure-web', action='store_true')
    parser.add_argument('--configure-station', action='store_true')
    args = parser.parse_args()
    if args.configure_web:
        web()
        print('Bird Atlas web login configured.')
    if args.configure_station:
        station()
        print('Bird Atlas station mode and detector settings initialized.')

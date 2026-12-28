"""Install and restore the native station's instance of the shared push sender."""
from pathlib import Path
import json
import subprocess
import tempfile

UNIT = Path.home() / '.config/systemd/user/bird-atlas-push.service'


def apply(base, release, backup):
    import push_install
    # Dependency installation completes before any live service is changed.
    runtime = push_install.prepare(base, release)
    before = push_install.snapshot()
    directory = Path(tempfile.mkdtemp(prefix='push-before-', dir=backup))
    record = {**before, 'unit': before['unit'].decode() if before['unit'] is not None else None}
    (directory / 'previous.json').write_text(json.dumps(record))
    UNIT.parent.mkdir(parents=True, exist_ok=True)
    UNIT.write_text(f'''[Unit]
Description=Bird Atlas starred bird push notifications
After=network-online.target

[Service]
ExecStart={runtime}/bin/python -B {base}/current/native_push.py
UMask=0077
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=default.target
''')
    try:
        subprocess.run(['systemctl', '--user', 'daemon-reload'], check=True)
        subprocess.run(['systemctl', '--user', 'enable', '--now', 'bird-atlas-push.service'], check=True)
        subprocess.run(['systemctl', '--user', 'restart', 'bird-atlas-push.service'], check=True)
    except BaseException:
        push_install.restore(before)
        raise
    return directory


def restore(backup):
    import push_install
    record = json.loads((Path(backup) / 'previous.json').read_text())
    record['unit'] = record['unit'].encode() if record['unit'] is not None else None
    push_install.restore(record)

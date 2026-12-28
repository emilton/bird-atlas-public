"""Password-confirmed reset of station observations and preferences."""
from contextlib import contextmanager, closing
import errno
import fcntl
import json
import os
from pathlib import Path
import pwd
import secrets
import shutil
import sqlite3
import subprocess
import time

CATALOG_TABLES = {'labels', 'label_types', 'taxonomic_classes', 'ai_models', 'audio_sources', 'schema_migrations', 'goose_db_version', 'migration_states', 'app_metadata'}


def clear_database(path, *, catalog=False):
    path = Path(path)
    if not path.is_file():
        return
    with closing(sqlite3.connect(path, timeout=20)) as db, db:
        db.execute('PRAGMA foreign_keys=OFF')
        db.execute('BEGIN IMMEDIATE')
        tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        for table in tables:
            if catalog and table in CATALOG_TABLES:
                continue
            db.execute('DELETE FROM "' + table.replace('"', '""') + '"')
        if db.execute('PRAGMA foreign_key_check').fetchone():
            raise RuntimeError('The reset could not preserve database integrity.')


def check_recording_store(clips):
    """Reject known filesystem failures before deleting observation history.

    This is a preflight, not a joint SQLite/filesystem transaction: an I/O
    failure or permission change during deletion can still interrupt a reset.
    """
    clips = Path(clips)
    if clips.is_symlink():
        raise ValueError('The recordings directory must not be a symlink.')
    if not clips.exists():
        return
    if not clips.is_dir():
        raise ValueError('The recordings path must be a directory.')
    pending = [clips]
    while pending:
        directory = pending.pop()
        if os.statvfs(directory).f_flag & os.ST_RDONLY:
            raise OSError(errno.EROFS, 'The recordings filesystem is read-only.')
        if not os.access(directory, os.R_OK | os.W_OK | os.X_OK):
            raise PermissionError(errno.EACCES, 'The recordings directory cannot be cleared.')
        with os.scandir(directory) as entries:
            pending.extend(Path(entry.path) for entry in entries
                           if entry.is_dir(follow_symlinks=False))


def clear_data(database, clips):
    clips = Path(clips)
    check_recording_store(clips)
    clear_database(database, catalog=True)
    if clips.is_dir():
        for child in clips.iterdir():
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink()


def preferences(*, embedded, push=None):
    import detector_settings, station_mode
    config = detector_settings.location().parent
    config.mkdir(parents=True, exist_ok=True)
    values = {detector_settings.location(): {**detector_settings.profile(), 'history': []},
              station_mode.location(): {'embedded': embedded, 'microphone': 'primary'},
              config/'display.json': {'horizontal': False},
              config/'microphone.json': {'microphone': 'automatic'},
              config/'thermal.json': {'enabled': True, 'target_c': 65}}
    for path, value in values.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.with_suffix('.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            temp = path.with_name('.reset-' + path.name)
            temp.write_text(json.dumps(value) + '\n'); temp.chmod(0o600); temp.replace(path)
    if push:
        clear_database(Path(push)/'push.sqlite3')
    generation = str(time.time_ns())
    (config/'reset-generation').write_text(generation + '\n')
    return {'reset': True, 'generation': generation}


@contextmanager
def paused_recorder():
    from portal_presence import Leases, live_state_path
    from live_audio import LOCK, ACTIVE
    with LOCK:
        if ACTIVE:
            raise ValueError('Stop live listening before resetting the station.')
    # USB and Wi-Fi can run as separate workers. Use the same file lock as
    # live_audio.microphone so a new listener cannot start during the reset.
    path = live_state_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.with_name('live-capture.lock').open('a') as capture:
        try:
            fcntl.flock(capture, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Stop live listening before resetting the station.') from None
        with recorder_stopped(Leases(path)):
            yield


@contextmanager
def recorder_stopped(leases):
    user = pwd.getpwuid(os.getuid()).pw_name
    unit = 'bird-atlas-recorder@' + user + '.service'
    session = secrets.token_hex(16)
    if subprocess.run(['systemctl', 'is-active', '--quiet', 'bird-atlas-portal-priority@' + user + '.service'], timeout=5).returncode:
        raise RuntimeError('The recorder pause controller is unavailable.')
    try:
        leases.change(session, True, True)
        deadline = time.monotonic() + 40
        while True:
            state = subprocess.check_output(['systemctl','show',unit,'-p','ActiveState','--value'], text=True, timeout=5).strip()
            if state in ('inactive', 'failed'):
                break
            if time.monotonic() > deadline:
                raise RuntimeError('The recorder is still closing. Try resetting again.')
            time.sleep(.25)
        # The pause lease can expire during a large reset. The native recorder
        # and test feeds take this same lock before running. Hold it through all
        # mutations, even if the controller queues a restart or the page closes.
        # The kernel releases both locks if this worker exits unexpectedly.
        with (Path.home() / '.bird-atlas-detector.lock').open('a') as detector:
            try:
                fcntl.flock(detector, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError('The detector is still in use. Try resetting again.') from None
            yield
    finally:
        leases.change(session, False, True)


def post(handler):
    import detector_settings, station_activity
    def reply(code, value):
        return handler.send(code, 'application/json', json.dumps(value).encode())
    if not handler.local_host() or handler.headers.get('Origin') != 'http://' + handler.headers.get('Host', ''):
        return handler.send_error(403)
    denied = detector_settings.password_authorization(handler.headers, required=True)
    if denied:
        return reply(denied[0], {'error': denied[1]})
    try:
        size = int(handler.headers.get('Content-Length', '0'))
        if handler.headers.get_content_type() != 'application/json' or not 0 < size <= 256:
            raise ValueError('Confirm the station reset.')
        if json.loads(handler.rfile.read(size)) != {'confirm': 'reset'}:
            raise ValueError('Confirm the station reset.')
        lockpath = detector_settings.location().with_name('reset.lock')
        with lockpath.open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with paused_recorder():
                clear_data(*station_activity.paths())
                result = preferences(embedded=True, push=Path.home()/'.local/share/bird-atlas/push')
        return reply(200, result)
    except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as error:
        return reply(503, {'error': 'Reset did not finish: ' + str(error)[:160]})

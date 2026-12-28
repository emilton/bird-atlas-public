"""Serialize native builds and packaging, and reject stale cached binaries."""
from contextlib import contextmanager, ExitStack
import fcntl
import hashlib
import json
from pathlib import Path
import time


@contextmanager
def cache_lock(directory, *, exclusive=False, timeout=30, name='.native-build.lock'):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    if Path(name).name != name:
        raise ValueError('The lock name must be a filename')
    with (directory / name).open('a') as stream:
        deadline = time.monotonic() + timeout
        operation = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        while True:
            try:
                fcntl.flock(stream, operation | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError('The native build cache is in use; no package was published.')
                time.sleep(min(.1, max(0, deadline-time.monotonic())))
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


@contextmanager
def publication_locks(*archives, exclusive=False):
    """Lock archive plus sidecars together; rank multiple paths to avoid deadlock.

    Package publication locks must be acquired before the native cache lock.
    Readers outside these helpers must still verify archive/sidecar consistency.
    """
    selected=sorted({Path(p).resolve() for p in archives},key=str)
    with ExitStack() as stack:
        for path in selected:
            stack.enter_context(cache_lock(path.parent,exclusive=exclusive,
                name='.'+path.name+'.publication.lock'))
        yield


def checked_metadata(build, target, expected):
    """The intended checkout and overlays must match, even for --build overrides."""
    raw = (Path(build) / 'build.json').read_bytes()
    metadata = json.loads(raw)
    for key, value in {'target': target, **expected}.items():
        if metadata.get(key) != value:
            raise ValueError('Native build provenance differs from current inputs: '+key)
    if set(metadata.get('binaries', {})) != {'birdnet-go', 'replay.test'}:
        raise ValueError('The native build must contain both recorder and replay binaries')
    return metadata, hashlib.sha256(raw).hexdigest()

"""Transient recognition events from the local recorder for the physical panel."""
from collections import deque
from contextlib import closing, contextmanager
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
import json
import socket
from threading import Condition, Event, Thread
import time

from bird_taxonomy import NON_AVIAN_SPECIES


# BirdNET v2.4 has three human labels. They must never become display events.
# Power tools is a sound class that isn't in the species exclusion list.
ENVIRONMENTAL = NON_AVIAN_SPECIES | {"power tools"}
MAX_EVENT_BYTES = 256 * 1024
MAX_AGE = 60


def environmental_code(scientific):
    key = scientific.casefold()
    return "env" + key.replace(" ", "") if key in ENVIRONMENTAL else ""


@dataclass(frozen=True)
class Candidate:
    stamp: int
    scientific: str
    name: str
    code: str
    status: str
    environmental: bool = False
    source: str = ""

    @property
    def key(self):
        # lastUpdated and hitCount change on subsequent analyses of the same call.
        return self.stamp, self.scientific, self.source

    def matches(self, saved):
        """Correlate one Pi's saved row with the first hit or a higher-scoring repeat."""
        # firstDetected is prediction time. The recorder backdates the best hit
        # by two seconds and can replace it throughout the 12-second window.
        if saved.detected_at is None or not -3 <= saved.detected_at - self.stamp <= 12:
            return False
        return (saved.scientific_name.casefold() == self.scientific.casefold()
                or bool(self.code and self.code == saved.code))


def sse_pending(response):
    """Only complete 'pending' lists are relevant. Ignore heartbeats and saves."""
    event, data, size = b"", [], 0
    while raw := response.readline(MAX_EVENT_BYTES - size + 1):
        size += len(raw)
        if size > MAX_EVENT_BYTES:
            raise ValueError("Detection stream event exceeds 256 KiB")
        line = raw.rstrip(b"\r\n")
        if not line:
            if event == b"pending" and data:
                try:
                    snapshot = json.loads(b"\n".join(data))
                    if isinstance(snapshot, list):
                        yield snapshot
                except (ValueError, RecursionError):
                    pass
            event, data, size = b"", [], 0
        elif line.startswith(b"event:"):
            event = line[6:].strip()
        elif line.startswith(b"data:"):
            data.append(line[5:].lstrip(b" "))


class PendingFeed:
    """Wake the renderer once per new candidate and once per decision."""

    def __init__(self, names, *, since=0):
        self.names = names
        self.since = since
        self.changed = Condition()
        self.updates = deque(maxlen=64)
        self.seen = {}

    def _candidate(self, item, wall):
        if not isinstance(item, dict):
            return None
        scientific = item.get("scientificName")
        status = item.get("status")
        stamp = item.get("firstDetected")
        source = item.get("sourceID", "")
        if (not isinstance(scientific, str) or scientific not in self.names
                or scientific.casefold().startswith("human ")
                or status not in ("active", "approved", "rejected")
                or type(stamp) is not int or stamp < self.since or not wall - MAX_AGE <= stamp <= wall
                or not isinstance(source, str) or len(source) > 256):
            return None
        # Use the trusted local label and artwork tables, never stream-supplied
        # display text, thumbnails, audio or source names.
        name, code = self.names[scientific]
        env = environmental_code(scientific)
        return Candidate(stamp, scientific, name, env or code, status, bool(env), source)

    def publish(self, snapshot, wall=None):
        wall = time.time() if wall is None else wall
        with self.changed:
            # The recorder sends the entire current set whenever any hit changes.
            # Keep identities across reconnects so older hits cannot wake the panel.
            self.seen = {key: state for key, state in self.seen.items() if key[0] >= wall - MAX_AGE}
            for item in snapshot:
                candidate = self._candidate(item, wall)
                if candidate is None:
                    continue
                previous = self.seen.get(candidate.key)
                if previous is not None and (previous != "active" or candidate.status == "active"):
                    continue
                self.seen[candidate.key] = candidate.status
                self.updates.append(candidate)
            if self.updates:
                self.changed.notify_all()

    def drain(self):
        with self.changed:
            updates = list(self.updates)
            self.updates.clear()
            return updates

    def wait(self, seconds):
        with self.changed:
            return self.changed.wait_for(lambda: bool(self.updates), timeout=max(0, seconds))


@contextmanager
def watch_pending(names):
    """Subscribe on loopback only. Recording and saved-row polling remain independent."""
    feed = PendingFeed(names, since=int(time.time()))
    stop = Event()
    stream = None

    def listen():
        nonlocal stream
        delay = 1
        while not stop.is_set():
            try:
                # The recorder sends a heartbeat every 15 seconds.
                with closing(HTTPConnection("127.0.0.1", 8080, timeout=25)) as connection:
                    connection.request("GET", "/api/v2/detections/stream", headers={"Accept": "text/event-stream"})
                    stream = connection.sock
                    if stop.is_set():
                        return
                    with connection.getresponse() as response:
                        if response.status == 200 and response.headers.get_content_type() == "text/event-stream":
                            delay = 1
                            for snapshot in sse_pending(response):
                                if stop.is_set():
                                    return
                                feed.publish(snapshot)
            except (OSError, ValueError, HTTPException, EOFError):
                pass  # Recorder startup and temporary disconnects are expected.
            finally:
                stream = None
            stop.wait(delay)
            delay = min(10, delay * 2)

    thread = Thread(target=listen, name="panel-detections", daemon=True)
    thread.start()
    try:
        yield feed
    finally:
        stop.set()
        sock = stream
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        thread.join(timeout=1)

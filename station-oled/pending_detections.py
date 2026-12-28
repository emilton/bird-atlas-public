"""Read-only early bird previews; saved detections remain owned by the recorder."""
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
import json
from threading import Event, Lock, Thread
import time

from bird_taxonomy import NON_AVIAN_SPECIES
from display import FEATURE_SECONDS, Report


DEFAULT_URL = "http://127.0.0.1:8080/api/v2/detections/stream"
# These are human-sound label types, rather than species, in the database.
# The pending stream omits label type, so exclude them explicitly here too.
NON_BIRD_LABELS = NON_AVIAN_SPECIES | {"human vocal", "human non-vocal", "human whistle"}


def sse_pending(response):
    """Parse complete SSE events, including multiline data, with bounded storage."""
    event, data, size = "", [], 0
    for line in response:
        size += len(line)
        if size > 262144:
            raise ValueError("Detection stream event exceeds 256 KiB")
        line = line.decode("utf-8").rstrip("\r\n")
        if not line:
            if event == "pending" and data:
                try:
                    value = json.loads("\n".join(data))
                    if isinstance(value, list):
                        yield value
                except ValueError:
                    pass  # A malformed event must not stop later valid updates.
            event, data, size = "", [], 0
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip(" "))


class PendingFeed:
    def __init__(self):
        self.wake = Event()
        self.lock = Lock()
        self.updates = deque(maxlen=64)

    def publish(self, snapshot):
        with self.lock:
            self.updates.append(snapshot)
            self.wake.set()

    def drain(self):
        with self.lock:
            updates = list(self.updates)
            self.updates.clear()
            self.wake.clear()
            return updates

    def wait(self, seconds):
        self.wake.wait(max(0, seconds))


@contextmanager
def watch_pending(url):
    # Import HTTP support only for deployments that enable early display updates.
    from http.client import HTTPException
    from urllib.request import ProxyHandler, build_opener

    feed, stop = PendingFeed(), Event()

    def listen():
        delay = 1
        opener = build_opener(ProxyHandler({}))
        while not stop.is_set():
            try:
                with opener.open(url, timeout=20) as response:
                    delay = 1
                    for snapshot in sse_pending(response):
                        if stop.is_set():
                            return
                        feed.publish(snapshot)
            except (OSError, ValueError, HTTPException, EOFError):
                pass
            # Clear a stranded provisional bird after a disconnect, with a short
            # grace for the database save that may already be in progress.
            feed.publish([])
            stop.wait(delay)
            delay = min(30, delay * 2)

    thread = Thread(target=listen, name="oled-detections", daemon=True)
    thread.start()
    try:
        yield feed
    finally:
        stop.set()
        thread.join(timeout=1)


@dataclass(frozen=True)
class Candidate:
    key: tuple
    scientific: str
    stamp: int
    status: str
    report: Report


class EarlyDisplay:
    """Select the newest candidate without replaying hits or older approvals."""

    def __init__(self, names):
        self.names = names
        self.report = self.appeared = self.current = None
        self.latest_order = None
        self.missing_since = None
        self.recent = deque(maxlen=64)

    def candidate(self, item, wall):
        if not isinstance(item, dict):
            return None
        scientific = item.get("scientificName", "")
        status = item.get("status")
        if (not isinstance(scientific, str) or scientific not in self.names
                or scientific.lower() in NON_BIRD_LABELS
                or status not in ("active", "approved", "rejected")):
            return None
        try:
            stamp = int(item["firstDetected"])
            if not 0 <= wall - stamp <= FEATURE_SECONDS:
                return None
            source = str(item.get("sourceID", ""))
            key = (stamp, scientific, source)
            name, code = self.names[scientific]
            report = Report("pending:" + repr(key), name, code,
                            datetime.fromtimestamp(stamp).strftime("%H:%M"),
                            scientific_name=scientific, detected_at=stamp, provisional=True)
            return Candidate(key, scientific, stamp, status, report)
        except (KeyError, ValueError, TypeError, OverflowError, OSError):
            return None

    def update(self, snapshot, now, wall=None):
        wall = time.time() if wall is None else wall
        items = [bird for item in snapshot if (bird := self.candidate(item, wall)) is not None]
        current = next((bird for bird in items if self.current and bird.key == self.current.key), None)
        if self.report and self.report.provisional:
            if current and current.status == "rejected":
                # A rejected candidate has no saved clip. Explain the outcome
                # for the remainder of its feature instead of abruptly sleeping.
                self.report = replace(self.report, provisional=False, rejected=True)
                self.missing_since = None
            elif current and current.status in ("active", "approved"):
                self.missing_since = None
            elif self.missing_since is None:
                self.missing_since = now
        active = max((bird for bird in items if bird.status == "active"), key=lambda bird: bird.key, default=None)
        if active and (self.latest_order is None or active.key > self.latest_order):
            self.current, self.report, self.appeared = active, active.report, now
            self.latest_order = active.key
            self.missing_since = None
            self.recent.append(active)

    def promote(self, saved):
        """Attach the saved clip to its preview; keep its original feature timer."""
        if self.report and self.report.rejected:
            return False
        if self.report and not self.report.provisional:
            if self.report.id == saved.id:
                self.report = saved  # The recorder may attach the clip path after saving the row.
                return True
            self.clear()  # A later saved bird still wins if its candidate event was missed.
            return False
        if not self.current or not self.report or not self.report.provisional or saved.detected_at is None:
            return False
        matches = [bird for bird in self.recent if bird.scientific == saved.scientific_name
                   and -15 <= saved.detected_at - bird.stamp <= 30]
        match = min(matches, key=lambda bird: abs(saved.detected_at - bird.stamp), default=None)
        if match is None or match.key != self.current.key:
            return False
        self.report = saved
        self.missing_since = None
        return True

    def clear(self):
        self.report = self.appeared = self.current = None
        self.missing_since = None

    def expire(self, now):
        if self.report and (now - self.appeared >= FEATURE_SECONDS or
                            (self.report.provisional and self.missing_since is not None
                             and now - self.missing_since >= 5)):
            self.clear()

"""One chronological pass through the evening's local recording day."""
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import warnings

from replay_sun import cutoff_epoch


START_HOUR = 20


class CallReplay:
    """Use local time for the window and visible, monotonic seconds for dwell."""

    def __init__(self, worker, load, seconds, *, state=None):
        self.worker, self.load, self.seconds = worker, load, seconds
        root = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
        self.state = state or root / "bird-atlas/display-replay.json"
        self.day = self.pending = None

    def _begin(self, day):
        if self.pending is not None:
            self.pending.cancel()
        self.day, self.cutoff = day, cutoff_epoch(day)
        self.current = self.pending = self.visible_since = self.after = None
        self.remaining = self.retry_at = 0
        self.finished = False
        try:
            data = json.loads(self.state.read_text())
            if data["day"] == day.isoformat():
                if data["after"] is not None:
                    stamp, row = data["after"]
                    if type(stamp) in (int, float) and type(row) is int:
                        self.after = (stamp, row)
                self.finished = data["finished"] is True
        except (OSError, KeyError, TypeError, ValueError):
            pass

    def _save(self):
        # Keep only the last completed position, never a second call history.
        data = dict(day=self.day.isoformat(), after=self.after, finished=self.finished)
        try:
            self.state.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", dir=self.state.parent, delete=False) as tmp:
                json.dump(data, tmp)
            os.replace(tmp.name, self.state)
        except OSError as exc:
            warnings.warn(f"Could not save display replay position: {exc}", RuntimeWarning)

    def shown(self, now):
        """Start counting after the panel has actually finished refreshing."""
        if self.visible_since is None:
            self.visible_since = now

    def update(self, now, wall, *, idle):
        local = datetime.fromtimestamp(wall)
        day = local.date() if local.hour >= START_HOUR else local.date() - timedelta(days=1)
        if day != self.day:
            self._begin(day)
        if self.finished or self.cutoff is None or wall >= self.cutoff:
            if self.pending is not None:
                self.pending.cancel()
            self.current = self.pending = self.visible_since = None
            return None

        elapsed = 0 if self.visible_since is None else max(0, now - self.visible_since)
        left = self.remaining - elapsed
        if not idle:
            self.remaining, self.visible_since = left, None
            # Live audio can add a new call even if a prefetch found an empty tail.
            if self.pending is not None:
                self.pending.cancel()
                self.pending = None
            return None

        # Fetch just one plot ahead so page changes don't flash Listening in between.
        if left <= 5 and self.pending is None and now >= self.retry_at:
            after = self.after
            if self.current:
                report, _ = self.current
                after = (report.detected_at, report.id)
            self.pending = self.worker.submit(self.load, day, after, wall)
        if left > 0 or self.pending is None or not self.pending.done():
            return self.current
        pending, self.pending = self.pending, None
        try:
            following = pending.result()
        except (OSError, sqlite3.Error, ValueError, OverflowError) as exc:
            warnings.warn(f"Could not read display replay: {exc}", RuntimeWarning)
            self.retry_at = now + 15
            return self.current
        if self.current:
            report, _ = self.current
            self.after = (report.detected_at, report.id)
        self.current, self.visible_since = following, None
        self.finished = following is None
        self.remaining = self.seconds
        if self.finished or self.after is not None:
            self._save()
        return self.current

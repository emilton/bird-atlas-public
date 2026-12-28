"""Show BirdNET detections on a Waveshare V4, with a saved-only web preview."""
import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager, nullcontext
from datetime import datetime, timedelta
from functools import partial
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
from threading import Event, Thread
import warnings
import wave

from display import ROOT, Report
import epaper
from epaper_layout import PLOT_SIZE

# The installed bundle carries the shared recorder modules beside this runner.
shared_source = ROOT / "station-lab/pi-kit"
if shared_source.is_dir():
    sys.path.append(str(shared_source))
from bird_taxonomy import BIRD_SPECIES
from portal_presence import Leases, live_state_path
from screen_preview import FramePublisher, frame_path
from wifi import watch_wifi


ENGLISH_LABELS = Path("internal/classifier/data/labels/V2.4/BirdNET_GLOBAL_6K_V2.4_Labels_en_us.txt")


def species_index(labels):
    names = {}
    if labels.is_file():
        for line in labels.read_text().splitlines():
            scientific, sep, name = line.partition("_")
            if sep:
                names[scientific] = (name, "")
    for path in sorted((ROOT / "regional-packs").glob("*/species.json")):
        for species in json.loads(path.read_text())["species"]:
            for key in [species["scientificName"], *species["lookupNames"], *species["birdnetV24Names"]]:
                names[key] = (species["commonName"], species["code"])
    # The recorder normalizes several older model names before broadcasting.
    aliases = Path(__file__).with_name("aliases.json")
    if not aliases.is_file():
        aliases = ROOT / "birdnet-go/internal/openfauna/data/aliases.json"
    if aliases.is_file():
        for original, current in json.loads(aliases.read_text()).items():
            if original in names:
                names.setdefault(current, names[original])
    return names


_SAVED_ROWS = """
    SELECT d.id, l.scientific_name, d.detected_at, d.clip_name, d.begin_time
    FROM detections d JOIN labels l ON l.id = d.label_id
    JOIN label_types t ON t.id = l.label_type_id
    LEFT JOIN taxonomic_classes c ON c.id = l.taxonomic_class_id
    WHERE """


def saved_report(row, names, *, physical=False):
    row_id, scientific, stamp, clip, begin_ms = row
    name, code = names.get(scientific, (scientific, ""))
    if physical:
        from pending_detections import environmental_code
        code = environmental_code(scientific) or code
    offset = stamp - begin_ms / 1000 if begin_ms else None
    return Report(row_id, name, code, datetime.fromtimestamp(stamp).strftime("%H:%M"), clip or "", offset,
                  scientific_name=scientific, detected_at=stamp)


def latest(db, names, *, physical=False, candidate=None, after=None):
    # The hub keeps its bird-only query. Only the panel also follows known
    # nonhuman sounds, even when the model assigns them the Aves class.
    predicate = "(t.name = 'species' AND " + BIRD_SPECIES + ")"
    params = ()
    if physical:
        from pending_detections import ENVIRONMENTAL
        params = tuple(sorted(ENVIRONMENTAL))
        sounds = "lower(l.scientific_name) IN (" + ",".join("?" for _ in params) + ")"
        predicate = ("t.name != 'human' AND lower(l.scientific_name) NOT LIKE 'human%' AND ("
                     + predicate + " OR " + sounds + ")")
    # Two species may be saved together. In that case give the one currently
    # being checked priority, even when its row was inserted first.
    if candidate and after is not None:
        predicate += " AND d.id > ?"
        params += (after,)
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.2)) as con:
        rows = con.execute(_SAVED_ROWS + predicate + " ORDER BY d.id DESC LIMIT ?",
                           params + (64 if candidate else 1,)).fetchall()
    for row in rows:
        report = saved_report(row, names, physical=physical)
        if candidate is None or candidate.matches(report):
            return report
    return None


def call_tile(directory, clip, offset=None, *, size=PLOT_SIZE):
    if Path(clip).suffix.lower() != ".wav":
        return None
    try:
        path = (directory / clip).resolve()
        if path.is_relative_to(directory) and path.is_file():
            from spectrogram import from_wav
            return from_wav(path, offset, size=size)
    except ImportError:
        warnings.warn("Install NumPy to show detection spectrograms.", RuntimeWarning)
    except (OSError, EOFError, ValueError, wave.Error):
        # The recorder may publish the detection before its WAV is ready.
        pass
    return None


def next_recording(db, names, clips, day, after, wall):
    """Load one bird plot off the panel thread without holding SQLite during audio I/O."""
    clips = clips.resolve()
    midnight = datetime.combine(day, datetime.min.time())
    start, end = midnight.timestamp(), (midnight + timedelta(days=1)).timestamp()
    cursor = after or (start, -1)
    query = _SAVED_ROWS + """
        t.name = 'species' AND lower(l.scientific_name) NOT LIKE 'human%'
        AND """ + BIRD_SPECIES + """
        AND d.detected_at >= ? AND d.detected_at < ? AND d.detected_at <= ?
        AND (d.detected_at, d.id) > (?, ?)
        AND lower(d.clip_name) LIKE '%.wav'
        ORDER BY d.detected_at, d.id LIMIT 32"""
    # The recorder may have already removed some clips. Advance past them
    # without using a five-minute turn or substituting another call's audio.
    while True:
        with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.2)) as con:
            rows = con.execute(query, (start, end, wall, *cursor)).fetchall()
        for row in rows:
            report = saved_report(row, names)
            tile = call_tile(clips, report.clip, report.call_offset)
            if tile is not None:
                return report, tile
        if len(rows) < 32:
            return None
        cursor = (rows[-1][2], rows[-1][0])


class CallPlot:
    """Only the current detection may publish a tile, even if its predecessor finishes late."""

    def __init__(self, worker, directory):
        self.worker = worker
        self.directory = directory
        self.key = None
        self.pending = None
        self.tile = None
        self.retry_at = self.fast_until = 0

    def update(self, report, *, size=PLOT_SIZE):
        key = (report.id, report.clip, report.call_offset, size) if report and report.saved and report.clip else None
        now = time.monotonic()
        if key != self.key:
            if self.pending is not None:
                self.pending.cancel()
            self.key, self.pending, self.tile = key, None, None
            self.retry_at, self.fast_until = now, now + epaper.NAME_SECONDS
        # Collect completed work every poll. Only starting another read of
        # a missing file is rate-limited, even when the clip path arrived late.
        if self.pending is not None and self.pending.done():
            self.tile = self.pending.result()
            self.pending = None
        if key and self.tile is None and self.pending is None and now >= self.retry_at:
            self.pending = self.worker.submit(call_tile, self.directory, report.clip, report.call_offset,
                                              size=size)
            if now >= self.fast_until:
                self.retry_at = now + 60
        return self.tile


def capture_running(card_file):
    """Read the actual PCM state without opening the microphone a second time."""
    if card_file is None:
        return True
    try:
        card = card_file.read_text().strip()
        if not card or not card.replace("_", "").isalnum():
            return False
        return any("state: RUNNING" in status.read_text()
                   for status in (Path("/proc/asound") / card / "pcm0c").glob("sub*/status"))
    except OSError:
        return False


def live_capture_running():
    """A listener owns a live lease and a real PCM capture, independent of BirdNET."""
    if not Leases(live_state_path()).read()['paused']:
        return False
    try:
        return any('state: RUNNING' in status.read_text()
                   for status in Path('/proc/asound').glob('card*/pcm*c/sub*/status'))
    except OSError:
        return False


def audio_receiving(url):
    """BirdNET watchdog samples from both local sound cards and FFmpeg streams."""
    from http.client import HTTPException
    from urllib.request import urlopen

    try:
        with urlopen(url, timeout=1) as response:
            sources = json.load(response)["sources"]
        for source in sources:
            if not isinstance(source, dict) or source.get("state") != "HEALTHY":
                continue
            if isinstance(source.get("last_dispatch"), str):
                stamp = datetime.fromisoformat(source["last_dispatch"].replace("Z", "+00:00"))
                if 0 <= time.time() - stamp.timestamp() < 15:
                    return True
    except (OSError, ValueError, TypeError, KeyError, HTTPException):
        pass
    return False


@contextmanager
def watch_audio_levels(url):
    """Follow the recorder's read-only SSE meter without opening a second camera stream."""
    from http.client import HTTPException
    from urllib.request import urlopen

    stop = Event()
    last_sample = float("-inf")

    def listen():
        nonlocal last_sample
        while not stop.is_set():
            try:
                with urlopen(url, timeout=12) as response:
                    for line in response:
                        if stop.is_set():
                            return
                        if line.startswith(b"data:"):
                            event = json.loads(line[5:])
                            if event.get("type") == "audio-level" and event.get("levels"):
                                last_sample = time.monotonic()
            except (OSError, ValueError, HTTPException, EOFError):
                pass
            stop.wait(1)

    worker = Thread(target=listen, name="recorder-levels", daemon=True)
    worker.start()
    try:
        yield lambda: time.monotonic() - last_sample < 15
    finally:
        stop.set()
        worker.join(timeout=1)


def display_sources(root):
    """Ask the home supervisor for running recorders. USB ports change on restart."""
    from http.client import HTTPException, HTTPResponse
    import socket

    try:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(1)
            sock.connect(str(root / "control.sock"))
            sock.sendall(b"GET /display-sources HTTP/1.0\r\n\r\n")
            with HTTPResponse(sock) as response:
                response.begin()
                if response.status != 200:
                    return {}, False
                snapshot = json.load(response)
        workers, live = snapshot["workers"], snapshot["live"]
        if isinstance(workers, dict) and isinstance(live, bool):
            return {ident: port for ident, port in workers.items()
                    if re.fullmatch(r"primary|[a-f0-9]{16}", ident)
                    and type(port) is int and 0 < port <= 65535}, live
    except (OSError, HTTPException, ValueError, TypeError, KeyError):
        pass  # The supervisor may still be starting. Never guess a recorder port.
    return {}, False


class DisplayRecorder:
    """Each recorder owns its row IDs and clip directory."""

    def __init__(self, database, clips, names, worker, port=None, *, physical=False):
        self.database, self.names = database, names
        self.plot = CallPlot(worker, clips.resolve())
        self.report = self.appeared = self.candidate = None
        self.physical = physical
        self.sequence = 0
        self.recognitions = deque(maxlen=32)
        self.available = self.capturing = False
        # Baseline on attachment so startup and switching never replay history.
        self.last_id = None if database.is_file() else 0
        self.poll(None)
        if port is not None:
            self.health_url = f"http://127.0.0.1:{port}/api/v2/health/audio"

    def clear(self):
        self.report = self.appeared = self.candidate = None
        self.plot.update(None)

    def recognize(self, event, now):
        if event.status != "active":
            # Only a database row confirms the sighting for the web preview.
            # A write may fail or be delayed after the recorder approves it.
            if self.candidate and event.key == self.candidate.key and event.status == "rejected":
                self.clear()
            return
        if self.recognitions and event.stamp < self.recognitions[-1].stamp:
            return
        self.clear()
        self.recognitions.append(event)
        self.candidate, self.appeared = event, now
        self.sequence -= 1
        self.report = Report(self.sequence, event.name, event.code,
                             datetime.fromtimestamp(event.stamp).strftime("%H:%M"),
                             scientific_name=event.scientific, detected_at=event.stamp, saved=False)

    def poll(self, now):
        try:
            if self.physical:
                newest = latest(self.database, self.names, physical=True)
            else:
                newest = latest(self.database, self.names)
            current_id = newest.id if newest else 0
            fresh = now is not None and self.last_id is not None and current_id > self.last_id
            if self.last_id is None and self.candidate and newest:
                fresh = self.candidate.matches(newest)
            if (fresh and self.candidate and newest.detected_at <= self.candidate.stamp + 12
                    and not self.candidate.matches(newest)):
                newest = latest(self.database, self.names, physical=True,
                                candidate=self.candidate, after=self.last_id)
        except sqlite3.DatabaseError:
            self.available = False
            return
        self.available = True
        if self.last_id is not None and current_id < self.last_id and not self.candidate:
            self.clear()
        if fresh and newest:
            # An earlier call may finish saving after a newer call was rejected.
            if self.candidate or not any(event.matches(newest) for event in self.recognitions):
                self.candidate = None
                self.report, self.appeared = newest, now
        elif self.report and newest and self.report.id == newest.id:
            self.report = newest  # A late clip does not restart the timer.
        self.last_id = current_id


class DisplaySources:
    def __init__(self, args, names, worker, is_capturing, live_feed, *, pending=None):
        self.args, self.names, self.worker = args, names, worker
        self.is_capturing, self.live_feed = is_capturing, live_feed
        self.root = getattr(args, "display_sources", None)
        self.recorders = {}
        self.live = False
        self.pending = pending
        if self.root:
            self.sync()
        else:
            clips = args.clips or args.database.parent / "clips"
            self.recorders[("primary", None)] = DisplayRecorder(
                args.database, clips, names, worker, physical=pending is not None)

    def close(self):
        for recorder in self.recorders.values():
            recorder.clear()

    def sync(self):
        workers, live = display_sources(self.root)
        for key in list(self.recorders):
            ident, port = key
            if workers.get(ident) != port:
                self.recorders.pop(key).clear()
        for ident, port in workers.items():
            if (ident, port) not in self.recorders:
                if ident == "primary":
                    database = self.args.database
                    clips = self.args.clips or database.parent / "clips"
                else:
                    database = self.root / ident / "data" / "observations.db"
                    clips = database.parent / "clips"
                self.recorders[ident, port] = DisplayRecorder(database, clips, self.names, self.worker, port=port)
        return live

    @property
    def available(self):
        # On the hub, fresh audio proves the mic is listening even during
        # a temporary SQLite checkpoint or before the first database opens.
        return self.live or any(r.capturing and (self.root is not None or r.available)
                                for r in self.recorders.values())

    def update(self, now):
        live = self.sync() if self.root else self.live_feed()
        for recorder in self.recorders.values():
            recorder.capturing = not live and (
                audio_receiving(recorder.health_url) if self.root else self.is_capturing())
            paused = not recorder.capturing or live != self.live
            if self.pending is not None:
                for event in self.pending.drain():
                    if not paused:
                        recorder.recognize(event, now)
            recorder.poll(now)
            if paused or (recorder.report and epaper.expired(recorder, now)):
                if recorder.candidate and not paused:
                    # A timed-out approval may still complete on disk.
                    recorder.recognitions.pop()
                recorder.clear()
        self.live = live
        # Compare detection times, never row IDs from different databases.
        return max((r for r in self.recorders.values() if r.report),
                   key=lambda r: (r.report.detected_at or 0, r.appeared), default=None)

    def wait(self, pause):
        if self.pending is None:
            time.sleep(pause)
        else:
            self.pending.wait(pause)


def run(present, args, names, current_wifi, is_capturing, *, live_feed=lambda: False):
    # Attach before startup so we can see birds arriving while the cover is up.
    stream = nullcontext(None)
    if getattr(args, "driver", None) == "epd2in13-v4":
        from pending_detections import watch_pending
        stream = watch_pending(names)
    with stream as feed, ThreadPoolExecutor(max_workers=1, thread_name_prefix="display-audio") as worker:
        with closing(DisplaySources(args, names, worker, is_capturing, live_feed, pending=feed)) as sources:
            cover = epaper.boot_frame(args.build, args.model_version)
            replay = None
            if getattr(args, "driver", None) == "epd2in13-v4":
                from call_replay import CallReplay
                clips = args.clips or args.database.parent / "clips"
                load = partial(next_recording, args.database, names, clips)
                replay = CallReplay(worker, load, epaper.FEATURE_SECONDS)
            epaper.render_station(present, current_wifi, sources, cover=cover, replay=replay)


def panel_presenter(panel, publisher, current_wifi):
    """Mask pending detections, including the last frame while a WAV is loading."""
    hidden = listening = None

    def present(frame, **options):
        nonlocal hidden, listening
        shown = panel.present(frame, **options)
        if getattr(panel, "page", None) == "checking":
            if shown is not hidden:
                hidden = shown
                listening = epaper.render(wifi=current_wifi(), horizontal=shown.size == epaper.LANDSCAPE,
                                          updated=time.strftime("%H:%M"))
            shown = listening
        else:
            hidden = listening = None
        publisher.present(shown)

    return present


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True, help="BirdNET-Go v2 observations.db")
    parser.add_argument("--build", type=Path, help="kit build.json or station run.json")
    parser.add_argument("--model-version", default="2.4", help="classifier version for the startup screen")
    parser.add_argument("--labels", type=Path, default=ROOT / "birdnet-go" / ENGLISH_LABELS)
    parser.add_argument("--clips", type=Path, help="WAV export directory (default: clips beside the database)")
    parser.add_argument("--capture-card-file", type=Path, default=os.getenv("BIRD_ATLAS_CAPTURE_CARD_FILE"),
                        help="show listening only while this ALSA card is actively capturing")
    parser.add_argument("--rotation", type=int, choices=(90, 270), default=270,
                        help="Waveshare mounting orientation (default 270)")
    parser.add_argument("--driver", choices=("virtual", "epd2in13-v4"),
                        default=os.getenv("BIRD_ATLAS_DISPLAY_DRIVER", "virtual"))
    parser.add_argument("--audio-health-url", default=os.getenv("BIRD_ATLAS_AUDIO_HEALTH_URL"),
                        help="BirdNET /api/v2/health/audio endpoint")
    parser.add_argument("--audio-level-url", help="BirdNET /api/v2/streams/audio-level SSE meter")
    parser.add_argument("--display-sources", type=Path, default=os.getenv("BIRD_ATLAS_DISPLAY_SOURCES"),
                        help="home microphone supervisor directory, including control.sock")
    args = parser.parse_args()
    if args.audio_level_url and args.audio_health_url:
        parser.error("Choose one recorder audio readiness endpoint.")
    if args.driver == "epd2in13-v4":
        if args.display_sources:
            parser.error("The Waveshare HAT requires the local Pi recorder.")
        hardware = epaper.hardware_panel(args.rotation)
        network = watch_wifi()
    elif args.driver == "virtual":
        hardware = nullcontext(epaper.VirtualPanel())
        network = nullcontext(lambda: None)
    else:
        parser.error(f"Unknown display driver: {args.driver}")
    publisher = FramePublisher(frame_path())
    names = species_index(args.labels)

    def capturing():
        if args.audio_health_url:
            return audio_receiving(args.audio_health_url)
        return capture_running(args.capture_card_file)

    capture = watch_audio_levels(args.audio_level_url) if args.audio_level_url else nullcontext(capturing)
    try:
        with hardware as panel, network as current_wifi, capture as is_capturing:
            present = panel_presenter(panel, publisher, current_wifi)
            run(present, args, names, current_wifi, is_capturing, live_feed=live_capture_running)
    except KeyboardInterrupt:
        pass
    finally:
        publisher.path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()

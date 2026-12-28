"""Waveshare 2.13-inch monochrome V4, Rev 2.1, on the Zero 2 W header."""
from contextlib import closing, contextmanager
from datetime import date
import json
import os
from pathlib import Path
import time

from PIL import Image

from epaper_layout import (LANDSCAPE, PORTRAIT, plot_size, render, render_replay,
                           scientific_label, startup_frame, with_updated)
from screen_preview import frame_path, horizontal_mode
from wifi import station_address


# BCM numbers. SPI0 owns CE0, MOSI and SCLK. The generic Waveshare helper
# also claims BCM18 as PWR, which would take the clock away from Codec Zero.
RST, DC, BUSY = 17, 25, 24
SPI = Path("/dev/spidev0.0")
CHIP = "/dev/gpiochip0"
FEATURE_SECONDS = 5 * 60
NAME_SECONDS = 10
CHECKING_TIMEOUT = 30  # Recover if the recorder disconnects before a decision.
STRIDE = 16
REFRESH_TIMEOUT = 15


def _read_object(path):
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def boot_frame(manifest, model):
    """Use a release date only when it belongs to the installed Bird Atlas kit."""
    build_day = None
    if manifest:
        platform = _read_object(manifest.with_name("platform-build.json"))
        stamp = _read_object(manifest.with_name("platform-date.json"))
        if platform.get("id") and platform["id"] == stamp.get("id"):
            try:
                build_day = date.fromisoformat(stamp.get("date"))
            except (TypeError, ValueError):
                pass
    return startup_frame(model, station_address(), build_day, horizontal=horizontal_mode())


def expired(source, now):
    lifetime = FEATURE_SECONDS if source.report.saved else CHECKING_TIMEOUT
    return now - source.appeared >= lifetime


def render_station(present, current_wifi, sources, *, cover=None, replay=None):
    """Reuse the artwork and lettering between visible changes."""
    started = time.monotonic()
    if cover is not None:
        present(cover, page="startup")
    previous = body = None
    plotted = tile = None
    last_detection = last_candidate = name_until = None
    waited_for_clip = False
    checking_until = None
    while True:
        now = time.monotonic()
        selected = sources.update(now)
        report = selected.report if selected else None
        if report and expired(selected, now):
            report = None
        ready = report is not None or body is not None or now - started >= (5 if sources.available else 90)
        if replay is not None:
            idle = ready and not report and sources.available and not sources.live
            entry = replay.update(now, time.time(), idle=idle)
            if entry is not None:
                recorded, spectrum = entry
                horizontal = horizontal_mode()
                key = (None, "replay", recorded, horizontal)
                if key != previous:
                    body = render_replay(recorded, spectrum, horizontal=horizontal)
                    previous = key
                present(body, page="replay", detection=recorded.id)
                replay.shown(time.monotonic())
                sources.wait(1)
                continue
        # A row may gain a recording later, or share an ID with another recorder.
        detection = (selected, report.id, selected.appeared) if report else None
        plot_key = (detection, report)
        if plot_key != plotted:
            plotted, tile = plot_key, None
        has_clip = report and report.saved and report.clip
        if has_clip and tile is None:
            tile = selected.plot.update(report, size=plot_size(report))
        wifi = None if report else current_wifi()
        # Count the time already visible before confirmation of this same
        # call. Neither a late WAV path nor a clock tick restarts that time.
        prior = previous[0] if previous else None
        matching = (report and report.saved and prior and not prior.saved
                    and last_detection[0] is selected
                    and (prior.code, prior.name) == (report.code, report.name)
                    and (last_candidate is None or last_candidate.matches(report)))
        label = scientific_label(report) if report else ""
        if not label or not prior or label != scientific_label(prior) or (
                detection != last_detection and not matching):
            name_until = None
        # Sounds without a separate scientific name keep their short clip wait.
        if not label and matching and checking_until is None:
            checking_until = now + 2
        if not label and tile is None and (
                (matching and now < checking_until)
                or (has_clip and now - selected.appeared < 1 and not waited_for_clip)):
            waited_for_clip = True
            present(None)
            sources.wait(1)
            continue
        waited_for_clip = False
        checking_until = None
        horizontal = horizontal_mode()
        # Prepare the spectrogram in parallel. Only its appearance is delayed.
        visible_tile = None if label and (name_until is None or now < name_until) else tile
        # Only the mode and address affect the page. Signal strength fluctuates.
        key = (report, visible_tile, wifi.mode if wifi else None, wifi.label if wifi else None,
               sources.available, sources.live, horizontal)
        if ready and key != previous:
            body = render(report, spectrum=visible_tile, waiting=not sources.available,
                          live_feed=sources.live, wifi=wifi, horizontal=horizontal)
            previous = key
        page = "normal" if sources.available else "waiting"
        if report:
            page = "bird" if report.saved else "checking"
        present(body, page=page, detection=detection)
        if label and name_until is None:
            # The initial full refresh consumes several seconds by itself.
            name_until = time.monotonic() + NAME_SECONDS
        last_detection = detection
        last_candidate = getattr(selected, "candidate", None)
        sources.wait(1)


def _clock_slot(local):
    return local.tm_year, local.tm_yday, local.tm_hour, local.tm_min // 5


class VirtualPanel:
    """Publish identical e-paper layouts on hosts without any GPIO or SPI."""

    def __init__(self):
        self.body = self.current = self.slot = self.detection = None

    def present(self, body, *, page="normal", detection=None):
        if body is None:
            return self.current
        local = time.localtime()
        slot = _clock_slot(local)
        if body != self.body or slot != self.slot or detection != self.detection:
            self.current = body if page in ("startup", "replay") else with_updated(body, time.strftime("%H:%M", local))
            self.body, self.slot, self.detection = body, slot, detection
        return self.current


def check_lines(chip):
    """Inspect before requesting anything. Even an unowned pin can be an output."""
    from gpiod.line import Direction

    for pin in (BUSY, RST, DC):
        line = chip.get_line_info(pin)
        if line.name != f"GPIO{pin}" or line.used:
            raise RuntimeError(f"Expected free GPIO{pin} on {CHIP}, found {line}")
        if pin == BUSY and line.direction != Direction.INPUT:
            raise RuntimeError("GPIO24 (pin 18) is driving BUSY. Disconnect the HAT with power off "
                               "and check the Codec Zero boot settings.")
    if not os.access(SPI, os.R_OK | os.W_OK):
        raise RuntimeError(f"Cannot access {SPI}. Check SPI0 and the service's spi group.")


def compare_inputs(chip):
    """With the HAT absent, compare the LED line with a free input on the Pi."""
    import gpiod
    from gpiod.line import Bias, Direction, Value

    if chip.get_line_info(DC).direction != Direction.INPUT:
        raise RuntimeError("The GPIO25 reference must be an input")

    def settings(busy, dc):
        return {pin: gpiod.LineSettings(direction=Direction.INPUT, bias=bias)
                for pin, bias in ((BUSY, busy), (DC, dc))}

    # Restore the test configuration's GPIO24 pull-off and GPIO25 default pull-down.
    initial = settings(Bias.DISABLED, Bias.PULL_DOWN)
    with chip.request_lines(consumer="atlas-input-check", config=initial) as lines:
        try:
            for bias in (Bias.PULL_DOWN, Bias.PULL_UP) * 3:
                lines.reconfigure_lines(settings(bias, bias))
                time.sleep(0.02)
                counts = [0, 0]
                for _ in range(100):
                    for i, value in enumerate(lines.get_values([BUSY, DC])):
                        counts[i] += value == Value.ACTIVE
                    time.sleep(0.002)
                print(f"{bias.name} high readings out of 100    GPIO24 {counts[0]}    GPIO25 {counts[1]}")
        finally:
            lines.reconfigure_lines(initial)


def panel_bytes(frame, rotation):
    """Match Beak-On's clockwise landscape transform and white end-of-row padding."""
    if frame.mode != "1" or frame.size not in (PORTRAIT, LANDSCAPE) or rotation not in (90, 270):
        raise ValueError("Expected a 122 × 250 or 250 × 122 one-bit frame and rotation 90 or 270")
    if frame.size == LANDSCAPE:
        frame = frame.transpose(Image.Transpose.ROTATE_270)
    if rotation == 270:
        frame = frame.transpose(Image.Transpose.ROTATE_180)
    ram = Image.new("1", (128, 250), 255)
    ram.paste(frame)
    return ram.tobytes()


def changed_window(old, new):
    """Return inclusive SSD1680 bounds in byte columns and physical gate rows."""
    changed = [i for i, (before, after) in enumerate(zip(old, new)) if before != after]
    if not changed:
        return None
    columns = [i % STRIDE for i in changed]
    return min(columns), changed[0] // STRIDE, max(columns), changed[-1] // STRIDE


def region(data, window):
    left, top, right, bottom = window
    return b"".join(data[row + left:row + right + 1]
                    for row in range(top * STRIDE, (bottom + 1) * STRIDE, STRIDE))


class Waveshare:
    def __init__(self, spi, lines, rotation):
        from gpiod.line import Value
        from threading import Lock

        self.spi, self.lines, self.rotation = spi, lines, rotation
        self.high, self.low = Value.ACTIVE, Value.INACTIVE
        self._lock = Lock()
        self.body = self.current = self.slot = None
        self.page = self.detection = None
        self._base_rotation = self._last_hour = None
        # The stamp lives in RAM. After a service restart, the previous
        # process may have exited with a waveform still in progress.
        self.stamp = frame_path().with_name("epaper-refresh")
        self.updated = float("-inf")
        if self.stamp.exists():
            try:
                stamp = float(self.stamp.read_text())
            except ValueError:  # Interrupted write. Check BUSY before reset.
                stamp = time.monotonic()
            if 0 <= stamp <= time.monotonic():
                self.updated = stamp

    def command(self, code, data=b""):
        self.lines.set_value(DC, self.low)
        self.spi.writebytes([code])
        if data:
            self.lines.set_value(DC, self.high)
            self.spi.writebytes2(data)

    def wait_busy(self, busy, timeout):
        deadline = time.monotonic() + timeout
        while (self.lines.get_value(BUSY) == self.high) != busy:
            if time.monotonic() >= deadline:
                raise TimeoutError(f"GPIO24 BUSY did not go {'high' if busy else 'low'}")
            time.sleep(0.005)

    def present(self, body, *, page="normal", detection=None):
        """Serialize frame selection, both image banks and the confirmed preview."""
        with self._lock:
            return self._present(body, page, detection)

    def _present(self, body, page, detection):
        if body is None:
            return self.current
        local = time.localtime()
        slot = _clock_slot(local)
        hour = local.tm_year, local.tm_yday, local.tm_hour, local.tm_isdst
        seed = (self._base_rotation != self.rotation or self.current is None
                or self.current.size != body.size)
        if (not seed and slot == self.slot and page == self.page
                and detection == self.detection and body == self.body):
            return self.current

        # A bird may change identity or gain its plot without leaving the
        # sightings screen. Only a change of screen type needs a full redraw.
        sightings = ("checking", "bird", "replay")
        sighting = page in sightings
        full = (seed or sighting != (self.page in sightings)
                or (not sighting and hour != self._last_hour))
        frame = body if page in ("startup", "replay") else with_updated(body, time.strftime("%H:%M", local))
        if seed or frame != self.current:
            self.stamp.write_text(str(time.monotonic()))
            # A failed write leaves the previous preview intact but neither
            # controller bank can be trusted for the next differential update.
            self._base_rotation = None
            try:
                self.refresh(frame, partial=not full)
            finally:
                self.updated = time.monotonic()
                self.stamp.write_text(str(self.updated))
            self.current, self._base_rotation, self._last_hour = frame, self.rotation, hour
        # Two detections can yield the exact same pixels within a minute.
        self.body, self.slot, self.page, self.detection = body, slot, page, detection
        return self.current

    def cursor(self, x, y):
        self.command(0x4e, bytes((x,)))
        self.command(0x4f, y.to_bytes(2, "little"))

    def refresh(self, frame, *, partial=False):
        data = panel_bytes(frame, self.rotation)
        # Cold power-up can hold BUSY high until reset. Check an in-flight
        # refresh before resetting again, including after a service restart.
        if time.monotonic() - self.updated < REFRESH_TIMEOUT:
            self.wait_busy(False, REFRESH_TIMEOUT)
        if partial:
            window = changed_window(panel_bytes(self.current, self.rotation), data)
            if window is None:
                return
            data = region(data, window)
        else:
            window = (0, 0, STRIDE - 1, PORTRAIT[1] - 1)
            self.lines.set_value(RST, self.high)
            time.sleep(0.150)
        self.lines.set_value(RST, self.low)
        time.sleep(0.001 if partial else 0.002)
        self.lines.set_value(RST, self.high)
        time.sleep(0.010 if partial else 0.120)
        self.wait_busy(False, 1)
        if partial:
            self.command(0x3c, b"\x80")  # Floating border for differential drive
        else:
            self.command(0x12)  # Software reset
            time.sleep(0.015)
            self.wait_busy(False, 1)
        self.command(0x01, b"\xf9\x00\x00")  # 250 gate lines
        self.command(0x11, b"\x03")  # Increment X then Y
        left, top, right, bottom = window
        self.command(0x44, bytes((left, right)))
        self.command(0x45, top.to_bytes(2, "little") + bottom.to_bytes(2, "little"))
        self.cursor(left, top)
        if not partial:
            self.command(0x3c, b"\x05")
            self.command(0x21, b"\x00\x80")
            self.command(0x18, b"\x80")  # Internal temperature sensor
            self.wait_busy(False, 1)
        self.command(0x24, data)
        if not partial:
            # Seed both image banks before the first differential waveform.
            self.cursor(left, top)
            self.command(0x26, data)
        # Both F7 (full) and FF (partial) disable the analog drive and OSC.
        self.command(0x22, b"\xff" if partial else b"\xf7")
        deadline = time.monotonic() + REFRESH_TIMEOUT
        try:
            self.command(0x20)
            self.wait_busy(True, 0.5)
            start = time.monotonic()
            self.wait_busy(False, REFRESH_TIMEOUT)
            duration = time.monotonic() - start
            if duration < 0.1:
                raise RuntimeError("GPIO24 BUSY pulse too short for a refresh")
        except BaseException:
            # The glass may be updating even when BUSY fails or systemd stops us.
            time.sleep(max(0, deadline - time.monotonic()))
            raise
        time.sleep(0.05)
        if partial:
            # The V4 swaps image banks. Match both to the confirmed pixels so
            # the next window can be anywhere, even disjoint from this one.
            for bank in (0x26, 0x24):
                self.cursor(left, top)
                self.command(bank, data)
            self.lines.set_value(DC, self.low)
        # Deep sleep (10h) or holding RST low keeps BUSY high and D3 lit.
        # GPIO24 remains an input throughout, including between updates.
        self.wait_busy(False, 1)
        kind = "partial" if partial else "full"
        print(f"Waveshare {frame.width}x{frame.height} {kind} refresh complete, "
              f"{len(data)} bytes per plane at {window}, BUSY high for {duration:.3f}s, idle low",
              flush=True)


@contextmanager
def hardware_panel(rotation):
    import gpiod
    from gpiod.line import Direction, Value
    import spidev

    with gpiod.Chip(CHIP) as chip, closing(spidev.SpiDev()) as spi:
        check_lines(chip)
        spi.open(0, 0)
        spi.mode = 0
        spi.max_speed_hz = 2_000_000
        config = {
            BUSY: gpiod.LineSettings(direction=Direction.INPUT),
            RST: gpiod.LineSettings(direction=Direction.OUTPUT, output_value=Value.ACTIVE),
            DC: gpiod.LineSettings(direction=Direction.OUTPUT, output_value=Value.INACTIVE),
        }
        with chip.request_lines(consumer="bird-atlas-epaper", config=config) as lines:
            try:
                yield Waveshare(spi, lines, rotation)
            finally:
                lines.set_value(DC, Value.INACTIVE)
                lines.set_value(RST, Value.ACTIVE)


if __name__ == "__main__":
    import argparse
    import gpiod
    import spidev

    parser = argparse.ArgumentParser(description="Check Pi header settings without sending display commands.")
    parser.add_argument("--compare-inputs", action="store_true",
                        help="Only with e-paper disconnected, briefly test weak pulls on GPIO24/25")
    args = parser.parse_args()
    with gpiod.Chip(CHIP) as chip:
        check_lines(chip)
        print("GPIO24 is an unused input, GPIO17/25 are free and SPI0.0 is accessible.")
        if args.compare_inputs:
            compare_inputs(chip)
    print("No display commands sent. This does not verify BUSY under panel drive.")

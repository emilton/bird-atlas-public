"""Render upright portrait or horizontal frames for the field recorder."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import re
from typing import Optional, Union

from PIL import Image, ImageDraw

from pixel_font import lettering
from wifi import WifiStatus


ROOT = Path(__file__).resolve().parent.parent
SIZE = (32, 128)
HORIZONTAL = (128, 32)
EDGE = 2
DIVIDER_X = 38
TEXT_X = DIVIDER_X + 3
TEXT_WIDTH = HORIZONTAL[0] - 2 * TEXT_X  # 46 pixels, with 2 clear pixels inside each rule.
BOOT_SECONDS = 3
BOOT_PASSES = 3
FIRST_LISTEN_SECONDS = 10
NOTICE_SECONDS = 10
WAKE_SECONDS = 10
HEARTBEAT_SECONDS = 60
SLEEP_SECONDS = HEARTBEAT_SECONDS - WAKE_SECONDS
MIC_FRAME_SECONDS = 0.25
FEATURE_SECONDS = 60
BOOT_ICON_Y = 6
ICON_Y = 4
RULE_GAP = 5
DIVIDER_Y = ICON_Y + 32 + 6
CLOCK_Y = DIVIDER_Y + 1 + RULE_GAP
LABEL_Y = CLOCK_Y + 11
LINE_HEIGHT = 9
LOWER_DIVIDER_Y = LABEL_Y + LINE_HEIGHT + 7 + RULE_GAP
SPECTRUM_Y = LOWER_DIVIDER_Y + 1 + RULE_GAP
CAPTION_Y = SPECTRUM_Y + 32 + 3
# RMS envelope of the opening 1.28 s of XC70185, in 40 ms bins.
CHICKADEE_SONG = (0, 0, 0, 0, 0, 1, 6, 6, 1, 4, 8, 10, 7, 7, 1, 1,
                  2, 7, 9, 11, 8, 3, 4, 6, 7, 9, 8, 4, 1, 0, 0, 0)


@dataclass(frozen=True)
class Report:
    id: Union[int, str]
    name: str
    code: str
    clock: str
    clip: str = ""
    call_offset: Optional[float] = None  # Detection time in seconds from the first WAV sample.
    scientific_name: str = ""
    detected_at: Optional[float] = None
    provisional: bool = False
    rejected: bool = False


def write(frame, value, y, *, center=False, phase=0.0, ink=255):
    """Slide a too-wide line between its ends, holding each end for reading."""
    label = lettering(value)
    overflow = label.width - frame.width
    if overflow > 0:
        t = (phase * 12) % (2 * overflow + 24)
        offset = min(overflow, max(0, t - 12), max(0, 2 * overflow + 24 - t))
        x = -round(offset)
    else:
        x = -overflow // 2 if center else 0
    frame.paste(ink, (x, y), label)


@lru_cache(maxsize=256)
def name_lines(name, width=SIZE[0]):
    # Preserve a short hyphenated word. Split a long compound at its own hyphen.
    tokens = []
    for word in name.split():
        parts = re.findall(r"[^-]+-?", word) if lettering(word).width > width else [word]
        tokens.extend(parts or [word])
    lines = []
    current = ""
    for token in tokens:
        joined = current + ("" if current.endswith("-") or not current else " ") + token
        if current and lettering(joined).width > width:
            lines.append(current)
            current = token
        else:
            current = joined
    if current:
        lines.append(current)
    return lines


@lru_cache(maxsize=48)
def portrait(code):
    path = ROOT / "bird-emoji" / "oled" / (code + "-32.png")
    if code and path.is_file():
        with Image.open(path) as source:
            return source.convert("1")
    # An unillustrated species gets an explicit placeholder.
    badge = Image.new("1", (32, 32))
    draw = ImageDraw.Draw(badge)
    draw.ellipse((6, 6, 25, 25), outline=255)
    glyph = lettering("?").resize((6, 14), Image.Resampling.NEAREST)
    badge.paste(glyph, (13, 10), glyph)
    return badge


def compose(icon, text, detail):
    """Keep the 32-pixel artwork and plot upright at their original resolution."""
    if text.width != SIZE[0]:
        frame = Image.new("1", HORIZONTAL)
        frame.paste(icon, (EDGE, 0))
        frame.paste(text, (TEXT_X, 0))
        draw = ImageDraw.Draw(frame)
        draw.line((DIVIDER_X, 3, DIVIDER_X, 28), fill=255)
        if detail is not None:
            right = frame.width - DIVIDER_X - 1
            draw.line((right, 3, right, 28), fill=255)
            frame.paste(detail, (frame.width - detail.width - EDGE, 0))
        return frame
    frame = Image.new("1", SIZE)
    frame.paste(icon, (0, ICON_Y))
    frame.paste(text, (0, DIVIDER_Y + 1))
    if detail is not None:
        frame.paste(detail, (0, SPECTRUM_Y))
    draw = ImageDraw.Draw(frame)
    for y in (DIVIDER_Y, LOWER_DIVIDER_Y):
        draw.line((3, y, 28, y), fill=255)
    return frame


def startup(commit, local, model, *, horizontal=False):
    frame = Image.new("1", HORIZONTAL if horizontal else SIZE)
    frame.paste(portrait("bkcchi"), (0, 0 if horizontal else BOOT_ICON_Y))
    # A two-line wordmark gives the native pixel strokes twice their normal weight.
    for word, y in (("bird", 43), ("net/", 56)):
        label = lettering(word)
        large = label.resize((label.width * 2, label.height * 2), Image.Resampling.NEAREST)
        frame.paste(large, (34, y - 40) if horizontal else (1, y))
    badge = Image.new("1", (26 if horizontal else 32, 20))
    ImageDraw.Draw(badge).rounded_rectangle((0, 0, badge.width - 1, 19), radius=3, fill=255)
    write(badge, "Model", 2, center=True, ink=0)
    write(badge, "v" + model, 11, center=True, ink=0)
    frame.paste(badge, (68, 6) if horizontal else (0, 75))
    build = Image.new("1", (32, 27))
    write(build, "Go build", 0, center=True)
    write(build, commit[:7], 9, center=True)
    if local:
        write(build, "local", 18, center=True)
    frame.paste(build, (96, 4 if local else 8) if horizontal else (0, 101))
    return frame


def boot_animation(cover):
    """Yield all three startup passes, using the same holds on the Pi and in previews."""
    top = 0 if cover.size == HORIZONTAL else BOOT_ICON_Y
    wave = Image.new("1", (32, 32))
    draw = ImageDraw.Draw(wave)
    for x, height in enumerate(CHICKADEE_SONG):
        draw.line((x, 15 - height, x, 15 + height), fill=255)
    for _ in range(BOOT_PASSES):
        for x in range(0, 32, 2):
            frame = cover.copy()
            frame.paste(wave.crop((x, 0, 32, 32)), (x, top))
            if x:
                ImageDraw.Draw(frame).line((x, top + 1, x, top + 30), fill=255)
            yield frame, 400 if x == 0 else 60
        yield cover, BOOT_SECONDS * 1000 - 400 - 15 * 60


def screen_phase(now, listening_since, detected_at=None, *, wall_time, startup_since=None):
    """Align idle windows to system-clock minutes; keep feature durations monotonic."""
    if detected_at is not None:
        expiry = detected_at + FEATURE_SECONDS
        if now < expiry:
            return "bird", expiry
    else:
        first_end = listening_since + FIRST_LISTEN_SECONDS
        if now < first_end:
            return "listening", first_end
        # Readiness and live-feed transitions get a fresh status window, but
        # only display startup may show the sleep notice.
        notice_end = (listening_since if startup_since is None else startup_since) + FIRST_LISTEN_SECONDS + NOTICE_SECONDS
        if now < notice_end:
            return "notice", notice_end
    # Re-read wall time every tick so clock corrections cannot leave Pis out of phase.
    offset = wall_time % HEARTBEAT_SECONDS
    if offset < WAKE_SECONDS:
        return "listening", now + WAKE_SECONDS - offset
    return "off", now + HEARTBEAT_SECONDS - offset


@lru_cache(maxsize=3)
def microphone(waves):
    icon = Image.new("1", (32, 32))
    draw = ImageDraw.Draw(icon)
    draw.rounded_rectangle((11, 2, 20, 19), radius=4, outline=255, width=2)
    draw.arc((7, 8, 24, 24), 0, 180, fill=255, width=2)
    draw.line((15, 24, 15, 28), fill=255, width=2)
    draw.line((11, 28, 20, 28), fill=255, width=2)
    if waves >= 1:
        for x in (5, 26):
            draw.line((x, 9, x, 13), fill=255)
    if waves >= 2:
        for x in (2, 29):
            draw.line((x, 7, x, 15), fill=255)
    return icon


@lru_cache(maxsize=128)
def name_pages(name, width=SIZE[0]):
    lines = name_lines(name, width)
    pages = []
    for i in range(0, len(lines), 2):
        page = lines[i:i + 2]
        extra = max(0, max(lettering(line).width for line in page) - width)
        pages.append((page, max(2.5, 2 + extra / 12)))
    return pages


def clock_and_label(frame, clock, lines, phase=0.0, *, paged=False):
    # Keep the clock steady if the last page of a long name has just one line.
    offset = LINE_HEIGHT // 2 if len(lines) == 1 and not paged else 0
    top = (frame.height - 27) // 2 + offset
    write(frame, clock, top, center=True)
    for row, line in enumerate(lines):
        write(frame, line, top + 11 + row * LINE_HEIGHT, center=True, phase=phase)


def network_footer(frame, wifi, phase):
    draw = ImageDraw.Draw(frame)
    y = 0 if frame.height == 32 else 6
    if wifi.mode == "offline":
        draw.line((10, y + 2, 21, y + 13), fill=255, width=2)
        draw.line((21, y + 2, 10, y + 13), fill=255, width=2)
    else:
        for index in range(4):
            x = 7 + 5 * index
            height = 3 * (index + 1) if index < wifi.bars else 1
            draw.rectangle((x, y + 13 - height, x + 2, y + 12), fill=255)
    label_y = 16 if frame.height == 32 else y + 19
    if wifi.mode in ("client", "hotspot") and wifi.label.endswith(".local"):
        write(frame, wifi.label.removesuffix(".local"), label_y, center=True, phase=phase)
        write(frame, ".local", label_y + 9, center=True)
    else:
        write(frame, wifi.label, label_y, center=True, phase=phase)


def monitor(report, *, current_clock, phase=0.0, feature_age=None, spectrum=None, wifi=WifiStatus(),
            mic_waves=None, live_feed=False, horizontal=False, waiting=False):
    """Compose the latest identification or the current listening state."""
    text = Image.new("1", (TEXT_WIDTH, 32) if horizontal else (32, LOWER_DIVIDER_Y - DIVIDER_Y - 1))
    detail = Image.new("1", (32, 32 if horizontal else SIZE[1] - SPECTRUM_Y))
    if report is not None and feature_age is not None:
        pages = name_pages(report.name, text.width)
        duration = sum(seconds for _, seconds in pages)
        if duration and feature_age < FEATURE_SECONDS:
            page_time = feature_age % duration
            for page, seconds in pages:
                if page_time < seconds:
                    break
                page_time -= seconds
            clock = report.clock
            if report.rejected:
                write(detail, "Not", 8, center=True)
                write(detail, "saved", 17, center=True)
            elif spectrum is not None and not report.provisional:
                detail.paste(spectrum, (0, 0))
                if horizontal:
                    clock += "   Audio"
                else:
                    write(detail, "Audio", CAPTION_Y - SPECTRUM_Y, center=True)
            else:
                # Approval and the WAV/FFT worker finish separately. Keep the
                # status visible until a plot can replace it in this same frame.
                write(detail, "Checking", 12, center=True, phase=feature_age)
            clock_and_label(text, clock, page, page_time, paged=len(pages) > 1)
            return compose(portrait(report.code), text, detail)
    if horizontal and wifi is None:
        # Virtual screens have no radio section.
        text = Image.new("1", (HORIZONTAL[0] - TEXT_X - EDGE, 32))
    if mic_waves is None:
        mic_waves = 2 - int(phase / MIC_FRAME_SECONDS) % 3
    if waiting:
        words = ("Waiting for", "recorder") if horizontal else ("Waiting", "for", "recorder")
        for i, word in enumerate(words):
            write(text, word, (8 if horizontal else RULE_GAP) + 10 * i, center=True)
    else:
        lines = (["live feed"] if horizontal else ["live", "feed"]) if live_feed else ["listening"]
        clock_and_label(text, current_clock, lines)
    if wifi is not None:
        network_footer(detail, wifi, phase)
    return compose(microphone(0 if waiting else mic_waves), text, detail if wifi is not None else None)


def phase_frame(mode, report=None, *, current_clock, phase=0.0, feature_age=None, spectrum=None,
                wifi=WifiStatus(), mic_waves=None, live_feed=False, horizontal=False):
    """None requests panel sleep. Other phases provide a complete replacement image."""
    if mode == "off":
        return None
    if mode == "notice":
        frame = Image.new("1", HORIZONTAL if horizontal else SIZE)
        top = frame.height // 2 - 11
        write(frame, "Screen", top, center=True)
        off = lettering("OFF")
        off = off.resize((off.width * 2, off.height * 2), Image.Resampling.NEAREST)
        frame.paste(off, ((frame.width - off.width) // 2, top + 12))
        return frame
    return monitor(report if mode == "bird" else None, current_clock=current_clock, phase=phase,
                   feature_age=feature_age, spectrum=spectrum, wifi=wifi, mic_waves=mic_waves,
                   live_feed=live_feed, horizontal=horizontal, waiting=mode == "waiting")


def panel_buffer(frame, rotation):
    """Adafruit accepts a native 128 × 32 frame, regardless of mounting."""
    if frame.size == HORIZONTAL:
        return frame if rotation == 90 else frame.transpose(Image.Transpose.ROTATE_180)
    return frame.transpose({90: Image.Transpose.ROTATE_90, 270: Image.Transpose.ROTATE_270}[rotation])

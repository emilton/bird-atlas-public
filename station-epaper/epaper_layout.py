"""Native, black-on-white status and detection pages for the 2.13-inch panel."""
from base64 import b64decode
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from epaper_art import archive_member, portrait


PORTRAIT = (122, 250)
LANDSCAPE = (250, 122)
FOOTER = 26
PLOT_SIZE = (112, 48)
FONT = Path(__file__).resolve().parent / "fonts" / "Literata.ttf"


def plot_size(report):
    """Request the same call detail with a regional portrait or the fallback."""
    return PLOT_SIZE


@lru_cache(maxsize=32)
def _font(size, bold=False):
    """Use the same Literata outlines on the Pi and in the home preview."""
    # Use integer advances even when a host also offers fractional RAQM layout.
    face = ImageFont.truetype(archive_member(FONT.name) or str(FONT), size,
                              layout_engine=ImageFont.Layout.BASIC)
    # Literata's axes are optical size and weight. Reinforce fine strokes
    # at small sizes before converting to solid black and white.
    if bold:
        axes = (10, 700)
    elif size <= 11:
        axes = (9, 580 if size == 11 else 520)
    elif size == 13:
        axes = (9, 430)
    else:
        axes = (10, 485 if size >= 18 else 420)
    face.set_variation_by_axes(list(axes))
    return face


def _label(draw, text, cx, cy, font):
    left, top, right, bottom = font.getbbox(text)
    draw.text((cx - (left + right) // 2, cy - (top + bottom) // 2),
              text, font=font, fill=0)


def _lines(text, font, width):
    lines = []
    current = ""
    for word in text.split():
        trial = (current + " " + word).strip()
        if current and font.getlength(trial) > width:
            lines.append(current)
            current = word
        else:
            current = trial
    if current:
        lines.append(current)
    return lines


def _fit(text, width, height, size=19, bold=True):
    def fits(font, line):
        left, _, right, _ = font.getbbox(line)
        return right - left <= width and font.getlength(line) <= width

    # Prefer whole words, then let an unusually long name wrap at a hyphen.
    choices = (text, text.replace("-", "- ")) if "-" in text and " " in text else (text,)
    for candidate in choices:
        for px in range(size, 8, -1):
            font = _font(px, bold)
            lines = _lines(candidate, font, width)
            if candidate != text:
                lines = [line.replace("- ", "-") for line in lines]
            if len(lines) * (px + 1) <= height and all(fits(font, line) for line in lines):
                return font, lines, px + 1
    # Even an unbroken 63-character host label must fit on the static screen.
    for px in (9, 8, 7):
        font = _font(px, bold)
        lines = [""]
        for char in text:
            if font.getlength(lines[-1] + char) > width:
                lines.append("")
            lines[-1] += char
        limit = max(1, height // (px + 1))
        if len(lines) <= limit or height < 16:
            break
    if len(lines) > limit:
        lines = lines[:limit]
        lines[-1] = lines[-1][:-3] + "..."
    return font, lines, px + 1


def _text(draw, text, cx, cy, width, height, *, size=19):
    font, lines, step = _fit(text, width, height, size, bold=False)
    y = cy - (len(lines) - 1) * step // 2
    for line in lines:
        _label(draw, line, cx, y, font)
        y += step


# Approved one-bit portraits for the startup and recorder pages.
_HEADPHONES_PNG = (
    b"iVBORw0KGgoAAAANSUhEUgAAAGgAAABoAQAAAAA1Z4gMAAACh0lEQVR4nG3UT2vUQBgG8GcY6VyW"
    b"DTnZwtJU/AC29LJCMQWvXgWPC4Jet3ipUMgsHnopircuiv0qs6DWQ6Rnb1lXrKd0Fi8RhnndmSTT"
    b"iA2E8CN/3sk7Mw+oe+AmybSjCqIjlc06ElRlQSbBgzSoOoRIgpZFNrsIWhyTPg/6nJB5GnSSkd0N"
    b"WieijaCdlaat7Av3dCvzvECaB30G+LW+APiZNfojV3p2syr8p9GN0qOulOpq4iSKRswVSBSvxd2D"
    b"R4CXXXPSQqeNboGptEq8ekgll0SRk+lhpASvomOvdTzZ73PFzxu93+oJyRaNTrcGEcPvepyQd6u+"
    b"kAet7lWDBF4W2M/0YA/3nYrV+EkPtmsxQuo1JIJJCEmQTtC5pwFGXgP3nkTaka2FWqT/kRVEutfI"
    b"bCIzw36rCMBhK+u03oevV2sYNSKnSgAvW3EjJJZeHwBhuKr74n43sUxH50Hu+srLeKWWtSKSkd72"
    b"8su/AMb1P4xTsmMwnTkt50TmCOmv1GlxSaQvyOa1iGj+jr6d+jputc/ix3Ec9LosyzJycvuil+d5"
    b"ftXIbkyn07NLpzdENo7jOBONqF+WVxVv5U4dNCEq9oLUGlP9oB9rUCJIc4z4JIjJMZu3Y6mYGuKg"
    b"ldkvBth1+uQ2HcZ98FaEoZBel261ywFTXt/dvY8RtB/1wn2m4HLPazmlM9JMRbXexklSQXPfiaos"
    b"yyuDIbzMozy/IGzWM2VcU0gK6btrd1ZNoYIrPw+0WZYlaTQ6yfO8nkWnmWsm4U6teRzHt0k9rKVd"
    b"QVpGTU708vwrmaTJF1+wSpvsmbhZUG0SKVeQh6zr5bmKWlk2ncrsOjH9Fmnll9p10ppu0t6cyX8B"
    b"+0qVP8CzOzkAAAAASUVORK5CYII="
)


@lru_cache(maxsize=1)
def _microphone():
    """Headphones for startup and the recorder status pages."""
    with Image.open(BytesIO(b64decode(_HEADPHONES_PNG))) as icon:
        return icon.copy()


def _station_art(frame, draw, horizontal, address):
    """The bird and the station address occupy the same pixels from startup."""
    cx, width = _column(horizontal)
    frame.paste(_microphone(), (4, 9) if horizontal else (9, 28))
    if address:
        _text(draw, address, cx, 81 if horizontal else 204, width, 18, size=15)


def _heading(draw, cx, width, *, replay=False):
    if replay:
        # Keep the same cap height, with room for the rules in landscape.
        text = "HEARD TODAY"
        size, gap = (11, 49) if width == 104 else (12, 52)
    else:
        text, size, gap = "BIRD ATLAS", 12, 45
    _label(draw, text, cx, 11, _font(size))
    draw.line((cx - width // 2, 11, cx - gap, 11), 0)
    draw.line((cx + gap, 11, cx + width // 2 - 1, 11), 0)


def _status_rows(horizontal):
    """Centers for the main status and its detail, including startup."""
    return (35, 60) if horizontal else (152, 179)


def _status(frame, draw, waiting, live_feed, wifi, horizontal):
    """Keep the bird and text rows steady when the recorder or network changes."""
    cx, width = _column(horizontal)
    _heading(draw, cx, width)
    status, detail = _status_rows(horizontal)
    if wifi is None:
        status = 56 if horizontal else 177
    if waiting:
        _text(draw, "Waiting for recorder", cx, status, width, 36, size=16)
    else:
        _text(draw, "Live feed" if live_feed else "Listening", cx, status, width, 22)
    address = None
    if wifi is not None:
        if wifi.mode in ("client", "hotspot") and _font(11).getlength(wifi.label) <= width:
            network = "Hotspot" if wifi.mode == "hotspot" else "Wi-Fi"
            _text(draw, network, cx, detail, width, 16, size=12)
            address = wifi.label
        else:
            _text(draw, wifi.label, cx, 71 if horizontal else 192, width, 40, size=15)
    _station_art(frame, draw, horizontal, address)


def _ink_rows(image):
    """Ignore the white padding above and below a portrait or text block."""
    bounds = ImageOps.invert(image).getbbox()
    if bounds is None:
        return image
    return image.crop((0, bounds[1], image.width, bounds[3]))


def _caption(text, width, height, size, bold=True, *, gap=2):
    """Space wrapped lines by their visible edges, including descenders."""
    font, lines, step = _fit(text, width, height, size, bold)
    rows = []
    for line in lines:
        row = Image.new("L", (width, step + 4), 255)
        _label(ImageDraw.Draw(row), line, width // 2, row.height // 2, font)
        rows.append(_ink_rows(_ink(row)))
    if not rows:
        return Image.new("1", (width, 0), 255)
    if len(rows) == 1:
        return rows[0]
    block = Image.new("1", (width, sum(row.height for row in rows) + gap * (len(rows) - 1)), 255)
    y = 0
    for row in rows:
        block.paste(row, (0, y))
        y += row.height + gap
    return block


def scientific_label(report):
    """The second name is optional, especially for non-bird sounds."""
    scientific = report.scientific_name.strip()
    return scientific if scientific.casefold() != report.name.strip().casefold() else ""


def _detection(frame, draw, report, spectrum, horizontal, *, replay=False):
    """Only the area below the common name changes when the plot arrives."""
    cx, width = _column(horizontal)
    bird_x = 56 if horizontal else cx
    _heading(draw, bird_x, 104 if horizontal else width, replay=replay)
    # The heading ends at row 15. Center the actual ink (not the PNG padding)
    # in a fixed band and let wrapped names grow down from the same first row.
    bird = _ink_rows(portrait(report.code))
    name_top = 4 if horizontal else 132
    bird_bottom = frame.height if horizontal else name_top
    frame.paste(bird, (bird_x - bird.width // 2, (16 + bird_bottom - bird.height) // 2))
    name = _caption(report.name, width, 42, 19)
    frame.paste(name, (cx - width // 2, name_top))

    top, bottom = name_top + name.height, frame.height - FOOTER
    if report.saved and spectrum is not None and spectrum.size == plot_size(report):
        _plot(frame, draw, spectrum, cx, (top + bottom + spectrum.height) // 2)
        return

    scientific = scientific_label(report)
    if scientific:
        latin = _caption(scientific, width, 30, 14, bold=False, gap=5)
        frame.paste(latin, (cx - width // 2, (top + bottom - latin.height) // 2))


def _plot(frame, draw, spectrum, cx, bottom):
    """Keep every time and frequency cell. The side marks indicate 2 kHz steps."""
    w, h = spectrum.size
    x, y = cx - w // 2, bottom - h
    frame.paste(ImageOps.invert(spectrum), (x, y))
    for step in range(5):
        row = y + round(step * (h - 1) / 4)
        length = 3 if step % 2 == 0 else 2
        draw.line((x - 1 - length, row, x - 2, row), 0)
        draw.line((x + w + 1, row, x + w + length, row), 0)


def _column(horizontal):
    return (178, 130) if horizontal else (61, 114)


def _ink(gray):
    return gray.point(lambda level: 255 if level >= 140 else 0, "1")


def with_updated(body, clock):
    """Stamp the actual local update minute in a separate, fixed strip."""
    frame = body.copy()
    # A landscape bird occupies the left column down to the last row.
    left = 122 if frame.size == LANDSCAPE else 0
    cx = _column(frame.size == LANDSCAPE)[0] - left
    strip = Image.new("L", (frame.width - left, FOOTER - 1), 255)
    draw = ImageDraw.Draw(strip)
    _label(draw, clock, cx, 12, _font(18))
    frame.paste(_ink(strip), (left, frame.height - strip.height))
    return frame


def startup_frame(model, address, build_day, *, horizontal=False):
    """Show the listening bird and a release date independent of the Pi clock."""
    frame = Image.new("L", LANDSCAPE if horizontal else PORTRAIT, 255)
    draw = ImageDraw.Draw(frame)
    cx, width = _column(horizontal)
    _station_art(frame, draw, horizontal, address)
    # The address stays above the rule. The build date takes the clock's place.
    status, version = _status_rows(horizontal)
    _label(draw, "Bird Atlas", cx, 12 if horizontal else 14, _font(21))
    _label(draw, "Starting", cx, status, _font(19))
    _text(draw, f"BirdNET v{model}", cx, version, width, 15, size=13)
    rule = frame.height - FOOTER
    draw.line((cx - width // 2, rule, cx + width // 2 - 1, rule), 0)
    # Avoid locale-dependent month names or a date inferred from install time.
    if build_day:
        month = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[build_day.month - 1]
        date_label = f"Built {build_day.day} {month} {build_day.year}"
    else:
        date_label = "Build date unknown"
    _text(draw, date_label, cx, frame.height - FOOTER // 2, width, 14, size=12)
    return _ink(frame)


def _finish(frame, horizontal, clock):
    cx, width = _column(horizontal)
    left, right = cx - width // 2, cx + width // 2 - 1
    baseline = frame.height - FOOTER
    ImageDraw.Draw(frame).line((left, baseline, right, baseline), 0)
    frame = _ink(frame)
    return with_updated(frame, clock) if clock else frame


def render_replay(report, spectrum, *, horizontal=False):
    """Reuse the live call layout with a fixed recording time in the footer."""
    frame = Image.new("L", LANDSCAPE if horizontal else PORTRAIT, 255)
    _detection(frame, ImageDraw.Draw(frame), report, spectrum, horizontal, replay=True)
    return _finish(frame, horizontal, f"at {report.clock}")


def render(report=None, *, waiting=False, live_feed=False, wifi=None, spectrum=None,
           horizontal=False, updated=None):
    """The station reuses the body between updates. Previews can include a timestamp."""
    frame = Image.new("L", LANDSCAPE if horizontal else PORTRAIT, 255)
    draw = ImageDraw.Draw(frame)
    if report is None:
        _status(frame, draw, waiting, live_feed, wifi, horizontal)
    else:
        _detection(frame, draw, report, spectrum, horizontal)
    return _finish(frame, horizontal, updated)

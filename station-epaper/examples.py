"""Export static, native e-paper screens and contact sheets in both orientations."""
import argparse
from datetime import date
from pathlib import Path
import subprocess

import numpy as np
from PIL import Image, ImageDraw

from display import ROOT, Report
from epaper_layout import _font, plot_size, render, startup_frame
from spectrogram import SECONDS, from_pcm
from wifi import WifiStatus


OUTPUT = ROOT / "output/station-epaper/epaper"
SAMPLE = [
    (Report(1, "Blue Jay", "blujay", "07:41"), 1),
    (Report(2, "Northern Cardinal", "norcar", "07:43"), 12),
    (Report(3, "Belted Kingfisher", "belkin1", "07:48"), 2),
]


def example_tile(bird, start, ffmpeg):
    """Use the credited field-guide recording and the panel's audio bins."""
    audio = ROOT / "field-guide/media/audio" / (bird.code + ".mp3")
    raw = subprocess.check_output([ffmpeg, "-nostdin", "-v", "error", "-ss", str(start), "-i", str(audio),
                                   "-t", str(SECONDS), "-ac", "1", "-ar", "16000", "-f", "s16le", "-"])
    if len(raw) != SECONDS * 16000 * 2:
        raise ValueError(f"Incomplete two-second example for {bird.name}")
    samples = np.frombuffer(raw, "<i2").astype(np.float32) / 32768
    return from_pcm(samples, 16000, size=plot_size(bird))


def views(tiles, *, horizontal=False, build_day=None):
    """Use the production renderer for every frame, with illustrative station details."""
    home = WifiStatus("client", address="grove.local")
    hotspot = WifiStatus("hotspot", address=home.address)
    yield "Startup", startup_frame("2.4", home.address, build_day, horizontal=horizontal)
    for caption, wifi, options in (
        ("Waiting", home, {"waiting": True}),
        ("Home Wi-Fi", home, {}),
        ("Hotspot", hotspot, {}),
        ("Live feed", home, {"live_feed": True}),
    ):
        yield caption, render(wifi=wifi, horizontal=horizontal, updated="07:40", **options)
    for bird, _ in SAMPLE:
        yield bird.name, render(bird, spectrum=tiles[bird.code], horizontal=horizontal, updated=bird.clock)


def sheet(frames, orientation):
    """Enlarge only for print, preserving the panel's exact pixel boundaries."""
    width, height = frames[0][1].size
    cols = 4 if width < height else 2
    rows = (len(frames) + cols - 1) // cols
    dx, dy = width * 2 + 28, height * 2 + 54
    paper = Image.new("RGB", (cols * dx + 36, rows * dy + 123), "#f4f1e8")
    draw = ImageDraw.Draw(paper)
    ink, muted = "#192b26", "#53665b"
    draw.text((30, 20), "Bird Atlas", font=_font(30, True), fill=ink)
    draw.text((paper.width - 30, 40), f"E-paper   /   {orientation}   /   {width} × {height} px",
              font=_font(17, False), fill=muted, anchor="rm")
    draw.line((30, 72, paper.width - 30, 72), fill="#acb9ad")
    for index, (caption, frame) in enumerate(frames):
        x, y = 30 + (index % cols) * dx, 114 + (index // cols) * dy
        draw.text((x, y - 29), caption, font=_font(16, True), fill=ink)
        draw.rounded_rectangle((x - 3, y - 3, x + width * 2 + 2, y + height * 2 + 2), radius=3, fill=ink)
        paper.paste(frame.resize((width * 2, height * 2), Image.Resampling.NEAREST), (x, y))
    draw.text((30, paper.height - 35), "Calls span two seconds from left to right and 0–8 kHz from bottom to top.",
              font=_font(14, False), fill=muted)
    draw.text((paper.width - 30, paper.height - 35), "Example times and Wi-Fi",
              font=_font(14, False), fill=muted, anchor="ra")
    return paper


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ffmpeg", default="ffmpeg", help="decoder for the field guide MP3s")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--build-day", type=date.fromisoformat, help="optional release date, YYYY-MM-DD")
    args = parser.parse_args()
    tiles = {bird.code: example_tile(bird, start, args.ffmpeg) for bird, start in SAMPLE}
    for orientation in ("portrait", "landscape"):
        frames = list(views(tiles, horizontal=orientation == "landscape", build_day=args.build_day))
        directory = args.output / orientation
        directory.mkdir(parents=True, exist_ok=True)
        for caption, frame in frames:
            frame.save(directory / (caption.lower().replace(" ", "-") + ".png"))
        sheet(frames, orientation).save(args.output / f"{orientation}-examples.png", optimize=True)


if __name__ == "__main__":
    main()

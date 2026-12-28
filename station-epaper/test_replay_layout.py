"""Compare the historical call screen to the live, plotted detection."""
from dataclasses import replace
import unittest
from unittest.mock import patch

from PIL import Image, ImageChops, ImageOps

from display import Report
import epaper_layout as layout


class ReplayLayoutTest(unittest.TestCase):
    bird = Report(1, "Blue Jay", "blujay", "10:34", scientific_name="Cyanocitta cristata")

    def setUp(self):
        self.tile = Image.new("1", layout.PLOT_SIZE)
        for x in range(self.tile.width):
            self.tile.putpixel((x, x * (self.tile.height - 1) // (self.tile.width - 1)), 255)

    def test_replay_only_replaces_heading_and_update_time(self):
        birds = [self.bird, Report(2, "Northern Rough-winged Swallow", "nrwswa", "06:12"),
                 Report(3, "Hoatzin", "", "23:59", scientific_name="Opisthocomus hoazin")]
        for horizontal, size in ((False, (122, 250)), (True, (250, 122))):
            for bird in birds:
                with self.subTest(horizontal=horizontal, bird=bird.name):
                    with patch("epaper_layout._label", wraps=layout._label) as draw:
                        frame = layout.render_replay(bird, self.tile, horizontal=horizontal)
                    labels = [call.args[1] for call in draw.call_args_list]
                    self.assertEqual(" ".join(labels), f"HEARD TODAY {bird.name} at {bird.clock}")
                    self.assertEqual((frame.mode, frame.size), ("1", size))
                    # Removing the footer leaves just the heading changed, even
                    # when part of the long common name shares its rows.
                    live = layout.render(bird, spectrum=self.tile, horizontal=horizontal)
                    delta = ImageChops.difference(live, frame)
                    delta = delta.crop((0, 0, frame.width, frame.height - layout.FOOTER + 1))
                    left, top, right, bottom = delta.getbbox()
                    self.assertGreaterEqual(left, 4)
                    self.assertGreater(top, 0)
                    self.assertLessEqual(right, 108 if horizontal else 118)
                    self.assertLessEqual(bottom, 16)
                    # All time and frequency cells of this exact call survive.
                    x = 122 if horizontal else 5
                    rule = frame.height - layout.FOOTER
                    self.assertTrue(any(
                        ImageOps.invert(frame.crop((x, y, x + 112, y + 48))) == self.tile
                        for y in range(rule - 74, rule - 47)))

    def test_call_time_changes_only_in_footer(self):
        other = replace(self.bird, clock="00:01")
        for horizontal in (False, True):
            before = layout.render_replay(self.bird, self.tile, horizontal=horizontal)
            after = layout.render_replay(other, self.tile, horizontal=horizontal)
            left, top, right, bottom = ImageChops.difference(before, after).getbbox()
            self.assertGreater(top, before.height - layout.FOOTER)
            self.assertLess(bottom, before.height)
            self.assertGreater(left, 122 if horizontal else 0)
            self.assertLess(right, before.width)

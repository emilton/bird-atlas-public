"""Check static e-paper frames without loading any Pi drivers."""
from dataclasses import replace
from datetime import date
from hashlib import sha256
from itertools import groupby
import json
import unittest
from unittest.mock import patch

from PIL import Image, ImageChops, ImageOps

from display import ROOT, Report
import epaper_layout
from epaper_art import portrait
from epaper_layout import FOOTER, PLOT_SIZE, _fit, _microphone, plot_size, render, startup_frame
from wifi import WifiStatus


class EpaperLayoutTest(unittest.TestCase):
    bird = Report(1, "Northern Rough-winged Swallow", "nrwswa", "07:41")

    def test_rounded_headphones_match_approved_pixels(self):
        icon = _microphone()
        self.assertEqual((icon.mode, icon.size), ("1", (104, 104)))
        self.assertEqual(sha256(icon.tobytes()).hexdigest(),
                         "56b798fea0a17763fcdad07ff6772f261d977265b0d49c57b98082dc021df0f3")

    def test_recorder_states_keep_the_startup_bird_and_address_in_place(self):
        icon = _microphone()
        for horizontal, x, y in ((False, 9, 28), (True, 4, 9)):
            startup = startup_frame("2.4", "cedar.local", date(2026, 12, 21), horizontal=horizontal)
            box = (122, 72, 250, 96) if horizontal else (0, 193, 122, 224)
            self.assertIsNotNone(ImageOps.invert(startup.crop(box)).getbbox())
            for waiting, live in ((False, False), (False, True), (True, False)):
                for mode in (None, "client", "hotspot", "connecting", "offline", "unknown"):
                    wifi = WifiStatus(mode, address="cedar.local") if mode else None
                    frame = render(horizontal=horizontal, waiting=waiting, live_feed=live,
                                   wifi=wifi, updated="07:20")
                    self.assertEqual(frame.crop((x, y, x + 104, y + 104)), icon)
                    if mode in ("client", "hotspot"):
                        self.assertEqual(frame.crop(box), startup.crop(box))

    def test_footer_rule_stays_fixed_across_all_pages(self):
        for horizontal, rule in ((False, 224), (True, 96)):
            pages = [startup_frame("2.4", "cedar.local", day, horizontal=horizontal)
                     for day in (None, date(2026, 12, 21))]
            for mode in ("client", "hotspot", "checking", "connecting", "offline", "unknown"):
                for options in ({}, {"live_feed": True}, {"waiting": True}):
                    pages.append(render(wifi=WifiStatus(mode, address="cedar.local"),
                                        horizontal=horizontal, updated="07:40", **options))
            for code in (self.bird.code, "missingbird", ""):
                report = replace(self.bird, code=code)
                tile = Image.new("1", plot_size(report))
                for saved, plot in ((False, None), (True, None), (True, tile)):
                    pages.append(render(replace(report, saved=saved), spectrum=plot,
                                        horizontal=horizontal, updated="07:40"))
            for frame in pages:
                # Ignore the landscape illustration in the left column.
                x = 126 if horizontal else 4
                band = frame.crop((x, rule - 1, x + 114, rule + 2))
                self.assertEqual(ImageOps.invert(band).getbbox(), (0, 1, 114, 2))
                self.assertEqual(band.crop((0, 1, 114, 2)).getextrema(), (0, 0))

    def assert_centered_portrait(self, frame, code, horizontal):
        icon = portrait(code)
        _, top, _, bottom = ImageOps.invert(icon).getbbox()
        x = 4 if horizontal else 9
        end = 122 if horizontal else 132
        band = frame.crop((x, 16, x + 104, end))
        _, start, _, stop = ImageOps.invert(band).getbbox()
        self.assertLessEqual(abs(start - (band.height - stop)), 1)
        self.assertEqual(band.crop((0, start, 104, stop)), icon.crop((0, top, 104, bottom)))

    def test_names_and_portrait_are_fixed_while_the_lower_section_changes(self):
        blue_jay = Report(1, "Blue Jay", "blujay", "07:38", scientific_name="Cyanocitta cristata")
        swallow = replace(self.bird, scientific_name="Stelgidopteryx serripennis")
        for bird in (blue_jay, swallow, replace(blue_jay, code=""), replace(swallow, code="missingbird")):
            for horizontal in (False, True):
                x, y, width = (113, 4, 130) if horizontal else (4, 132, 114)
                name = epaper_layout._caption(bird.name, width, 42, 19)
                upper = []
                for saved, plotted in ((False, False), (True, False), (True, True)):
                    plot = Image.new("1", PLOT_SIZE, 255) if plotted else None
                    with patch("epaper_layout._label", wraps=epaper_layout._label) as draw:
                        frame = render(replace(bird, saved=saved), horizontal=horizontal,
                                       spectrum=plot, updated="07:40")
                    labels = [call.args[1] for call in draw.call_args_list]
                    self.assertEqual(labels.count("07:40"), 1)
                    self.assertNotIn(bird.clock, labels)
                    self.assertNotIn("Updated", labels)
                    self.assertNotIn("Saved", labels)
                    self.assertNotIn("Checking", labels)
                    self.assertEqual(frame.crop((x, y, x + width, y + name.height)), name)
                    self.assert_centered_portrait(frame, bird.code, horizontal)
                    upper.append(frame.crop((0, 0, frame.width, y + name.height)))
                    if plotted:
                        self.assertNotIn(bird.scientific_name.split()[0], " ".join(labels))
                    else:
                        self.assertIn(bird.name + " " + bird.scientific_name, " ".join(labels))
                        lower = frame.crop((x, y + name.height, x + width, frame.height - FOOTER))
                        _, top, _, bottom = ImageOps.invert(lower).getbbox()
                        self.assertGreaterEqual(top, 10)
                        self.assertLessEqual(abs(top - (lower.height - bottom)), 1)
                        rows = ImageOps.invert(lower).getprojection()[1]
                        gaps = [len(list(run)) for ink, run in groupby(rows) if not ink]
                        self.assertIn(5, gaps[1:-1])
                self.assertEqual(upper[0], upper[1])
                self.assertEqual(upper[0], upper[2])

    def test_absent_or_repeated_scientific_label_is_omitted(self):
        dog = Report(1, "Dog", "envdog", "07:41")
        self.assertEqual(render(dog), render(replace(dog, scientific_name="dog")))

    def test_status_rows_have_clear_space_above_the_fixed_footer(self):
        for horizontal in (False, True):
            for mode in ("client", "hotspot"):
                for live in (False, True):
                    wifi = WifiStatus(mode, address="cedar.local")
                    frame = render(horizontal=horizontal, live_feed=live, wifi=wifi, updated="07:40")
                    if horizontal:
                        frame = frame.crop((112, 0, 250, 122))
                    rows = ImageOps.invert(frame).getprojection()[1]
                    gaps = [len(list(run)) for ink, run in groupby(rows) if not ink][1:-1]
                    with self.subTest(horizontal=horizontal, mode=mode, live=live):
                        self.assertEqual(len(gaps), 5 if horizontal else 6)
                        self.assertGreaterEqual(min(gaps[:-1]), 7 if horizontal else 10)
                    # The approved Literata clock has 13 rows of ink in a 25-row strip.
                    self.assertGreaterEqual(gaps[-1], 5)
                    self.assertLessEqual(abs(gaps[-1] - rows[::-1].index(1)), 2)

    def test_native_size_and_polarity_in_both_mountings(self):
        for horizontal, size in ((False, (122, 250)), (True, (250, 122))):
            frame = render(self.bird, horizontal=horizontal)
            self.assertEqual((frame.mode, frame.size), ("1", size))
            self.assertEqual(frame.getpixel((0, 0)), 255)
            self.assert_centered_portrait(frame, self.bird.code, horizontal)

    def test_startup_date_stays_below_address_in_both_orientations(self):
        for horizontal, size in ((True, (250, 122)), (False, (122, 250))):
            def cover(day):
                return startup_frame("2.4", "cedar.local", day, horizontal=horizontal)
            frame = cover(date(2026, 12, 21))
            self.assertEqual((frame.mode, frame.size), ("1", size))
            change = ImageChops.difference(frame, cover(date(2027, 9, 30))).getbbox()
            self.assertGreaterEqual(change[1], frame.height - FOOTER + 6)
            self.assertLess(change[3], frame.height)
            self.assertNotEqual(frame, cover(None))
            x, y = (4, 9) if horizontal else (9, 28)
            self.assertEqual(frame.crop((x, y, x + 104, y + 104)), _microphone())

    def test_regional_titles_fit_without_truncation(self):
        names = {row["commonName"] for path in (ROOT / "regional-packs").glob("*/species.json")
                 for row in json.loads(path.read_text())["species"]}
        self.assertIn(self.bird.name, names)
        for width, height in ((114, 52), (130, 37), (114, 46), (114, 42), (130, 42)):
            for name in names:
                font, lines, step = _fit(name, width, height)
                self.assertEqual(" ".join(lines), name)
                self.assertLessEqual(step * len(lines), height)
                self.assertTrue(all(font.getlength(line) <= width for line in lines))

    def test_startup_uses_the_listening_rows_without_a_waveform(self):
        for horizontal in (False, True):
            with patch("epaper_layout._label", wraps=epaper_layout._label) as draw:
                frame = startup_frame("2.4", "cedar.local", date(2026, 12, 21), horizontal=horizontal)
                render(wifi=WifiStatus("client", address="cedar.local"), horizontal=horizontal)
            centers = {call.args[1]: call.args[3] for call in draw.call_args_list}
            self.assertEqual(centers["Starting"], centers["Listening"])
            self.assertEqual(centers["BirdNET v2.4"], centers["Wi-Fi"])
            # In landscape the bird is in a separate column.
            if horizontal:
                frame = frame.crop((112, 0, 250, 122))
            rows = ImageOps.invert(frame).getprojection()[1]
            gaps = [len(list(run)) for ink, run in groupby(rows) if not ink][1:-1]
            self.assertEqual(len(gaps), 5 if horizontal else 6)
            self.assertGreaterEqual(min(gaps), 4 if horizontal else 7)

    def test_only_common_name_uses_bold_literata(self):
        bird = Report(1, "Blue Jay", "blujay", "07:38", scientific_name="Cyanocitta cristata")
        with patch("epaper_layout._label", wraps=epaper_layout._label) as draw:
            render(bird, updated="07:40")
        for call in draw.call_args_list:
            text, face = call.args[1], call.args[-1]
            self.assertEqual(face.getname()[0], "Literata")
            expected = epaper_layout._font(face.size, text == "Blue Jay")
            self.assertEqual(bytes(face.getmask(text)), bytes(expected.getmask(text)))
        regular = epaper_layout._caption(bird.name, 114, 42, 19, bold=False)
        bold = epaper_layout._caption(bird.name, 114, 42, 19)
        self.assertGreater(bold.histogram()[0], regular.histogram()[0])

    def test_clock_is_centered_alone_in_the_footer(self):
        wifi = WifiStatus("client", address="cedar.local")
        for horizontal in (False, True):
            with patch("epaper_layout._label", wraps=epaper_layout._label) as draw:
                before = render(wifi=wifi, updated="08:55", horizontal=horizontal)
            labels = {call.args[1]: call.args[-1].getname() for call in draw.call_args_list}
            self.assertNotIn("Updated", labels)
            for text in ("cedar.local", "08:55"):
                self.assertEqual(labels[text], labels["BIRD ATLAS"])
            start = 122 if horizontal else 0
            footer = before.crop((start, before.height - FOOTER + 1, before.width, before.height))
            left, top, right, bottom = ImageOps.invert(footer).getbbox()
            self.assertLessEqual(abs(start + (left + right) / 2 - (178 if horizontal else 61)), 1)
            self.assertLessEqual(abs(top - (footer.height - bottom)), 2)

    def test_only_update_time_changes_the_clock(self):
        for horizontal in (False, True):
            for report in (None, self.bird):
                before = render(report, updated="09:55", horizontal=horizontal)
                after = render(report, updated="10:00", horizontal=horizontal)
                diff = ImageChops.difference(before, after).getbbox()
                self.assertGreaterEqual(diff[1], before.height - FOOTER + 1)
                self.assertLess(diff[2], before.width)
                self.assertLess(diff[3], before.height)
                if report:
                    other = replace(report, clock="16:12")
                    self.assertEqual(before, render(other, updated="09:55", horizontal=horizontal))

    def test_small_plot_replaces_status_and_latin_name_without_replacing_the_bird(self):
        tile = Image.new("1", (112, 48))
        for x in range(tile.width):
            tile.putpixel((x, x * (tile.height - 1) // (tile.width - 1)), 255)
        for bird in (self.bird, Report(9, "Hoatzin", "", "07:07", scientific_name="Opisthocomus hoazin")):
            self.assertEqual(plot_size(bird), tile.size)
            for horizontal in (False, True):
                def show(report, spectrum=None):
                    return render(report, horizontal=horizontal, updated="07:10", spectrum=spectrum)

                self.assertEqual(show(bird), show(bird, Image.new("1", (112, 104))))
                checking = replace(bird, saved=False)
                self.assertEqual(show(checking), show(checking, tile))
                frame = show(bird, tile)
                self.assertEqual(frame, show(replace(bird, clock="16:12", scientific_name="Other"), tile))
                self.assertNotEqual(frame, show(bird))
                self.assert_centered_portrait(frame, bird.code, horizontal)
                x = 122 if horizontal else 5
                # The final 48-row plot is centered in the space under the name.
                self.assertTrue(any(ImageOps.invert(frame.crop((x, y, x + 112, y + 48))) == tile
                                    for y in range(frame.height - FOOTER - 74, frame.height - FOOTER - 47)))

    def test_static_status_ignores_signal_fluctuations_but_tracks_address_and_mode(self):
        wifi = WifiStatus("client", dbm=-55, address="grove.local")
        for horizontal in (False, True):
            def show(network, **kwargs):
                return render(horizontal=horizontal, wifi=network, **kwargs)

            listening = show(wifi)
            self.assertEqual(listening, show(replace(wifi, dbm=-82)))
            self.assertNotEqual(listening, show(replace(wifi, address="river.local")))
            self.assertNotEqual(listening, show(replace(wifi, mode="hotspot")))
            self.assertNotEqual(listening, show(wifi, live_feed=True))
            self.assertNotEqual(listening, show(wifi, waiting=True))
            long_host = "w" * 63 + ".local"
            original = show(replace(wifi, address=long_host))
            for index in (0, 62):
                changed = long_host[:index] + "a" + long_host[index + 1:]
                self.assertNotEqual(original, show(replace(wifi, address=changed)))

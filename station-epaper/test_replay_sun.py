from datetime import date, datetime
from importlib.util import find_spec
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from replay_sun import cutoff_epoch


class SunriseTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(time.tzset)
        env = patch.dict(os.environ, HOME=tmp.name, TZ="America/New_York")
        env.start()
        self.addCleanup(env.stop)
        time.tzset()
        for key in ("BIRD_ATLAS_LATITUDE", "BIRD_ATLAS_LONGITUDE"):
            os.environ.pop(key, None)
        self.path = Path(tmp.name) / ".config/bird-atlas/recorder/field.yaml"
        self.path.parent.mkdir(parents=True)
        self.evening = date(2026, 3, 7)
        self.nyc = {"latitude": 40.7128, "longitude": -74.006}

    def test_both_dst_transitions(self):
        self.path.write_text(json.dumps({"birdnet": self.nyc}))
        # New York sunrise 07:18 EDT and 06:26 EST, respectively.
        # https://www.timeanddate.com/sun/usa/new-york?month=3&year=2026
        # https://www.timeanddate.com/sun/usa/new-york?month=11&year=2026
        for evening, cutoff in [(self.evening, datetime(2026, 3, 8, 6, 48)),
                                (date(2026, 10, 31), datetime(2026, 11, 1, 5, 56))]:
            with self.subTest(evening=evening):
                self.assertAlmostEqual(cutoff_epoch(evening), cutoff.timestamp(), delta=90)

    def test_override_and_southern_hemisphere_new_year(self):
        self.path.write_text(json.dumps({"birdnet": self.nyc}))
        os.environ.update(TZ="Pacific/Auckland", BIRD_ATLAS_LATITUDE="-36.8485",
                          BIRD_ATLAS_LONGITUDE="174.7633")
        time.tzset()
        # https://www.timeanddate.com/sun/new-zealand/auckland?month=1&year=2026
        expected = datetime(2026, 1, 1, 5, 34)
        self.assertAlmostEqual(cutoff_epoch(date(2025, 12, 31)), expected.timestamp(), delta=90)

    def test_chicago_default_for_unset_and_invalid_configuration(self):
        os.environ["TZ"] = "America/Chicago"
        time.tzset()
        # Chicago sunrise 07:15 CST on December 23.
        # https://www.timeanddate.com/sun/usa/chicago?month=12&year=2026
        evening = date(2026, 12, 22)
        chicago = cutoff_epoch(evening)
        self.assertAlmostEqual(chicago, datetime(2026, 12, 23, 6, 45).timestamp(), delta=90)
        self.assertFalse(self.path.exists())
        for config in (None, [], {}, {"latitude": 0, "longitude": 0},
                       dict(self.nyc, locationconfigured=False), dict(self.nyc, latitude=True),
                       dict(self.nyc, latitude=91), dict(self.nyc, latitude="nan"),
                       dict(self.nyc, longitude="-inf"), dict(self.nyc, longitude=-181)):
            with self.subTest(config=config):
                self.path.write_text(json.dumps({"birdnet": config}))
                self.assertEqual(cutoff_epoch(evening), chicago)
        self.path.write_text("birdnet: [")
        self.assertEqual(cutoff_epoch(evening), chicago)
        self.path.write_text(json.dumps({"birdnet": self.nyc}))
        saved = cutoff_epoch(evening)
        self.assertNotEqual(saved, chicago)
        os.environ["BIRD_ATLAS_LATITUDE"] = "53"
        self.assertEqual(cutoff_epoch(evening), saved)

    @unittest.skipUnless(find_spec("yaml"), "Managed YAML is read on Pi installations")
    def test_recorder_yaml(self):
        self.path.write_text("birdnet:\n  locationconfigured: true\n  latitude: 40.7128\n  longitude: -74.006\n")
        self.assertAlmostEqual(cutoff_epoch(self.evening), datetime(2026, 3, 8, 6, 48).timestamp(), delta=90)

    def test_no_sunrise(self):
        os.environ.update(BIRD_ATLAS_LATITUDE="69.65", BIRD_ATLAS_LONGITUDE="18.96", TZ="Europe/Oslo")
        time.tzset()
        for evening in (date(2026, 6, 20), date(2026, 12, 20)):
            self.assertIsNone(cutoff_epoch(evening))

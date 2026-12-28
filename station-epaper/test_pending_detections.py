"""Exercise the local pending stream without a recorder, panel or network."""
from dataclasses import replace
from email.message import Message
from io import BytesIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

from display import Report

ROOT = Path(__file__).resolve().parent.parent
if (ROOT / "station-lab/pi-kit").is_dir():
    sys.path.append(str(ROOT / "station-lab/pi-kit"))
from pending_detections import MAX_EVENT_BYTES, PendingFeed, sse_pending, watch_pending


NAMES = {
    "Corvus brachyrhynchos": ("American Crow", "amecro"),
    "Cyanocitta cristata": ("Blue Jay", "blujay"),
    "Dog": ("Dog", ""),
    "Power tools": ("Power tools", ""),
    "Orchelimum agile": ("Agile Meadow Katydid", ""),
    "Human vocal": ("Human vocal", ""),
    "Human non-vocal": ("Human non-vocal", ""),
    "Human whistle": ("Human whistle", ""),
}


def item(scientific="Corvus brachyrhynchos", stamp=100, status="active", **overrides):
    return dict(scientificName=scientific, firstDetected=stamp, status=status,
                sourceID="mic", **overrides)


class StreamTests(unittest.TestCase):
    def test_only_complete_pending_lists(self):
        response = BytesIO(
            b": heartbeat\n\nevent: detection\ndata: [1]\n\n"
            b"event: pending\ndata: bad json\n\nevent: pending\ndata: {}\n\n"
            b"event: pending\r\ndata: [\r\ndata: {\"status\": \"active\"}]\r\n\r\n"
            b"event: pending\ndata: []\n\nevent: pending\ndata: [2]\n")
        self.assertEqual(list(sse_pending(response)), [[{"status": "active"}], []])

    def test_bound_incomplete_event(self):
        with self.assertRaises(ValueError):
            list(sse_pending(BytesIO(b"data: " + b"x" * MAX_EVENT_BYTES)))

    def test_live_wake_and_snapshot_deduplication(self):
        feed = PendingFeed(NAMES)
        self.assertFalse(feed.wait(0))
        feed.publish([item(species="untrusted", lastUpdated=99, hitCount=1)], wall=100)
        self.assertTrue(feed.wait(0))
        event, = feed.drain()
        self.assertEqual(event.name, "American Crow")
        self.assertEqual(event.key, (100, "Corvus brachyrhynchos", "mic"))
        self.assertFalse(event.environmental)
        feed.publish([item(lastUpdated=102, hitCount=2)], wall=102)
        self.assertFalse(feed.wait(0))
        feed.publish([item(), item("Dog", 103)], wall=103)
        self.assertEqual([x.code for x in feed.drain()], ["envdog"])
        feed.publish([item(status="approved"), item("Dog", 103, "rejected")], wall=116)
        self.assertEqual([x.status for x in feed.drain()], ["approved", "rejected"])
        feed.publish([], wall=117)
        feed.publish([item(), item(status="rejected"), item("Dog", 103, "rejected")], wall=118)
        self.assertFalse(feed.wait(0))
        feed.publish([item(stamp=119)], wall=119)
        self.assertNotEqual(feed.drain()[0].key, event.key)

    def test_invalid_stale_historical_and_human_events_are_ignored(self):
        feed = PendingFeed(NAMES, since=99)
        feed.publish([None, [], {}, item("Unknown"), item([]), item(status="saved"),
                      item(stamp=98), item(stamp=103), item(stamp=100.0),
                      item("Human vocal"), item("Human non-vocal"), item("Human whistle")], wall=100)
        feed.publish([item()], wall=161)
        self.assertFalse(feed.wait(0))

    def test_environmental_sounds_use_their_own_portraits(self):
        feed = PendingFeed(NAMES)
        feed.publish([item("Orchelimum agile"), item("Power tools"), item("Dog")], wall=100)
        entries = feed.drain()
        self.assertTrue(all(x.environmental for x in entries))
        self.assertEqual([x.code for x in entries], ["envorchelimumagile", "envpowertools", "envdog"])

    def test_save_matches_first_hit_and_later_stronger_hit_with_alias(self):
        feed = PendingFeed(NAMES)
        feed.publish([item()], wall=100)
        candidate, = feed.drain()
        saved = Report(1, "Crow", "amecro", "13:00", scientific_name="Corvus brachyrhynchos",
                       detected_at=98)
        self.assertTrue(candidate.matches(saved))
        self.assertTrue(candidate.matches(replace(saved, scientific_name="Alias", detected_at=112)))
        self.assertFalse(candidate.matches(replace(saved, scientific_name="Cyanocitta cristata", code="blujay")))
        for stamp in (None, 87, 113):
            self.assertFalse(candidate.matches(replace(saved, detected_at=stamp)))
        self.assertFalse(replace(candidate, code="").matches(replace(saved, code="", scientific_name="Other")))

    def test_recorder_reconnect_does_not_repeat_preview(self):
        def response(*updates):
            stream = BytesIO(b"".join(b"event: pending\ndata: " + json.dumps([x]).encode() + b"\n\n"
                                      for x in updates))
            stream.status = 200
            stream.headers = Message()
            stream.headers["Content-Type"] = "text/event-stream; charset=utf-8"
            return stream

        connection = Mock()
        connection.getresponse.side_effect = [response(item()), response(item(), item(status="approved"))]
        with patch("pending_detections.HTTPConnection", return_value=connection) as http, \
                patch("pending_detections.time.time", return_value=100), watch_pending(NAMES) as feed:
            self.assertTrue(feed.wait(0.75))
            self.assertEqual([x.status for x in feed.drain()], ["active"])
            self.assertTrue(feed.wait(2))
            self.assertEqual([x.status for x in feed.drain()], ["approved"])
            self.assertEqual(http.call_count, 2)
            http.assert_called_with("127.0.0.1", 8080, timeout=25)
            connection.request.assert_called_with("GET", "/api/v2/detections/stream",
                                                  headers={"Accept": "text/event-stream"})


if __name__ == "__main__":
    unittest.main()

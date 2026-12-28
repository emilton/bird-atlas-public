"""Exercise browser streaming and takeover of an abandoned microphone preview."""
from contextlib import contextmanager
from io import BytesIO
import os
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "station-lab/pi-kit"))
import server


class LiveAudioTests(unittest.TestCase):
    def test_embedded_listening_stops_recognition_and_survives_browsing_interactions(self):
        mode = {"embedded": True, "microphone": "primary"}
        player = Mock(stdout=BytesIO(b"audio")); player.poll.return_value = None
        with patch.object(server.station_mode, "read", return_value=mode), \
                patch.object(server, "tickets", {}), patch.object(server, "held", {}), \
                patch.object(server, "live_players", set()), patch.object(server, "discover", return_value={}), \
                patch.object(server, "stop_worker") as stop, patch.object(server.Path, "read_text", return_value="rtsp://fixture"), \
                patch.object(server.subprocess, "Popen", return_value=player):
            with server.LOCK:
                token = server.ticket("primary")
            with server.capture(token, True) as (stopped, stream):
                stop.assert_called_once_with("primary")
                self.assertIn("primary", server.held)
                # The browsing pause leaves an explicitly granted listener alone.
                from email.message import Message
                headers = Message(); body = b'{"session":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","active":true}'
                headers["Content-Type"] = "application/json"; headers["Content-Length"] = str(len(body))
                headers["X-Atlas-Owner"] = "1"
                request = Mock(headers=headers, rfile=BytesIO(body))
                with patch.object(server.BROWSING.leases, "change", return_value={"paused":True}):
                    server.Handler.presence(request)
                self.assertFalse(stopped.is_set())
                player.terminate.assert_not_called()
            self.assertEqual(server.held, {})
            player.terminate.assert_called_once()

    def test_single_fetch_negotiates_uncompressed_audio_and_keeps_mp3_clients(self):
        samples = bytes.fromhex("7fff800000010000")
        for accept, pcm, mime in [("audio/L16", True, "audio/L16; rate=24000; channels=1"),
                                  ("*/*", False, "audio/mpeg")]:
            @contextmanager
            def fixture(token, raw):
                self.assertEqual((token, raw), ("test", pcm))
                read, write = os.pipe()
                with os.fdopen(write, "wb") as writer:
                    writer.write(samples)
                with os.fdopen(read, "rb") as stream:
                    yield threading.Event(), stream

            handler = Mock(headers={"Accept": accept}, wfile=BytesIO())
            with patch.object(server, "capture", fixture):
                server.Handler.stream(handler, "test")
            handler.send_header.assert_any_call("Content-Type", mime)
            self.assertEqual(handler.wfile.getvalue(), samples)

    def test_explicit_restart_waits_for_old_listener_and_revokes_pending_grants(self):
        stopped = threading.Event()
        with patch.object(server, "tickets", {}), patch.object(server, "held", {}):
            with server.LOCK:
                old = server.ticket(server.PRIMARY)
                server.held[server.PRIMARY] = ("active", stopped)
                with self.assertRaises(server.Conflict):
                    server.ticket(server.PRIMARY)
                self.assertFalse(stopped.is_set())

            def close_listener():
                if stopped.wait(2):
                    with server.listener_released:
                        server.held.pop(server.PRIMARY)
                        server.listener_released.notify_all()

            listener = threading.Thread(target=close_listener)
            listener.start()
            with server.LOCK:
                new = server.ticket(server.PRIMARY, replace=True)
            listener.join()
            self.assertTrue(stopped.is_set())
            self.assertNotIn(old, server.tickets)
            self.assertIn(new, server.tickets)

class StationSummaryTests(unittest.TestCase):
    def test_status_uses_the_same_metadata_route_online_and_distinguishes_a_pause_from_failure(self):
        def item(ident, state):
            return dict(id=ident,name=ident,state=state,enabled=True,restricted=False)
        with patch.object(server, 'computer_model', return_value='Apple MacBook Air'), \
                patch.object(server, 'catalog', return_value=[item('primary','Monitoring'),item('usb','Live feed')]):
            summary=server.station_summary()
            self.assertEqual(summary['detector'],'Live listening')
            self.assertEqual(summary['audio'],'1 monitoring · 1 live')
            self.assertEqual(summary['model'],'Apple MacBook Air')
        with patch.object(server,'catalog',return_value=[item('usb','Paused for browsing')]):
            self.assertEqual(server.station_summary()['detector'],'Paused for browsing')
        with patch.object(server,'catalog',return_value=[item('usb','Waiting for recorder')]):
            self.assertEqual(server.station_summary()['detector'],'Waiting for recorder')


if __name__ == "__main__":
    unittest.main()

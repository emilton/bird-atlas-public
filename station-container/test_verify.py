"""Check standalone sign-in against the real station worker over loopback."""
import hashlib
from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import verify

KIT = Path(__file__).resolve().parents[1] / "station-lab/pi-kit"
with patch.object(sys, "path", [str(KIT / "atlas-site"), str(KIT), *sys.path]):
    import image_defaults
    import native_web
    import server
    import station_activity
    import station_status


@unittest.skipUnless(hasattr(hashlib, "scrypt"), "requires OpenSSL scrypt")
class VerifyTests(unittest.TestCase):
    def test_standalone_login_and_trusted_loopback(self):
        class Station(server.StationHandler):
            def log_message(self, *args):
                pass

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            site = root / "site"
            (site / "atlas").mkdir(parents=True)
            html = '<body data-source="station">'
            for name in ("activity.css", "activity.js", "station-feed.js"):
                data = name.encode()
                (site / name).write_bytes(data)
                html += f'<script src="{name}?v={hashlib.sha256(data).hexdigest()[:16]}"></script>'
            (site / "index.html").write_text(html)
            for name in ("index.html", "settings.html", "status.html"):
                (site / "atlas" / name).touch()
            screen = root / "screen"
            screen.touch()
            env = {"XDG_CONFIG_HOME": directory, "BIRD_ATLAS_DATABASE": str(root / "empty.db"),
                   "BIRD_ATLAS_SCREEN_FILE": str(screen), "BIRD_ATLAS_HTTP_HOST": "bird-atlas"}
            password = "fixture password"
            with patch.dict(os.environ, env), patch.object(server, "SITE", site), \
                    patch.object(station_status, "cached_snapshot", return_value={"services": {}, "saved": {}}), \
                    patch("detector_settings.getpass", return_value=password), \
                    ThreadingHTTPServer(("127.0.0.1", 0), Station) as worker:
                auth = native_web.Verifier(image_defaults.web())
                thread = threading.Thread(target=worker.serve_forever, kwargs={"poll_interval": .01})
                thread.start()
                try:
                    verify.verify(f"http://127.0.0.1:{worker.server_port}/birds/", False)
                    # Exercise a single-label bookmark with the host header unchanged.
                    connect = socket.create_connection
                    with patch.object(native_web, "machine_request", return_value=False), \
                            patch.object(native_web, "verifier", return_value=auth), \
                            patch.object(socket, "create_connection", side_effect=lambda address, *a, **kw:
                                         connect(worker.server_address, *a, **kw)), \
                            patch.object(verify, "getpass", side_effect=[password, "wrong"]):
                        verify.verify("http://bird-atlas/", False, login=True)
                        with self.assertRaisesRegex(RuntimeError, "HTTP 401"):
                            verify.verify("http://bird-atlas/", False, login=True)
                finally:
                    worker.shutdown()
                    thread.join()


if __name__ == "__main__":
    unittest.main()

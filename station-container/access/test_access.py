import base64
import hashlib
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

from access import COOKIE, PUBLIC_ORIGIN, Server, Verifier
import install_access


def basic(user, password):
    return "Basic " + base64.b64encode((user + ":" + password).encode()).decode()


class AccessTests(unittest.TestCase):
    def test_install_uses_an_explicit_https_origin_and_preserves_it_on_rotation(self):
        with patch.object(install_access, "UNIT", self.root / "service"), patch.dict(install_access.os.environ, clear=True):
            with self.assertRaises(SystemExit):
                install_access.public_origin()
            install_access.UNIT.write_text("Environment=BIRD_ATLAS_PUBLIC_ORIGIN=https://station.example\n")
            self.assertEqual(install_access.public_origin(), "https://station.example")
            for value in ("http://station.example", "https://station.example/path", "https://one\nEnvironment=other"):
                with patch.dict(install_access.os.environ, BIRD_ATLAS_PUBLIC_ORIGIN=value), self.assertRaises(SystemExit):
                    install_access.public_origin()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.write_password("fixture password")
        (self.root / "check-token").write_text("fixture-check-token-with-at-least-32-characters")
        self.now = 0
        self.verifier = Verifier(self.root, lambda: self.now)

    def tearDown(self):
        self.temp.cleanup()

    def write_password(self, password):
        salt = bytes(range(16))
        digest = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1, dklen=32)
        (self.root / "password.scrypt").write_text(salt.hex() + ":" + digest.hex())

    def test_deny_missing_wrong_malformed_and_accept_valid(self):
        for value in ["", "Bearer invalid", "Basic invalid", basic("other", "fixture password"), basic("station", "wrong")]:
            self.assertEqual(self.verifier.authorize(value), 401)
        self.assertEqual(self.verifier.authorize(basic("station", "fixture password")), 204)
        self.assertEqual(self.verifier.authorize(basic("bird", "fixture password")), 401)

    def test_optional_viewing_secret_survives_reinstall_and_invalidates_old_sessions(self):
        path = self.root / "password.scrypt"
        station = path.read_bytes()
        self.assertEqual(install_access.viewing_verifier(station, b""), station)
        cookie = COOKIE + "=" + self.verifier.new_session()
        with patch.object(install_access, "getpass", return_value="private fixture for viewing"):
            viewer = install_access.viewing_verifier(station, station, separate=True)
        self.assertNotIn(b"private fixture", viewer)
        path.write_bytes(viewer)
        self.assertFalse(self.verifier.session_valid(cookie))
        self.assertEqual(self.verifier.authorize(basic("station", "fixture password")), 401)
        self.assertEqual(self.verifier.authorize(basic("station", "private fixture for viewing")), 204)
        self.assertEqual(install_access.viewing_verifier(station, viewer), viewer)
        with self.assertRaises(ValueError):
            install_access.viewing_verifier(station, viewer[:-2])

    def test_viewing_secret_cannot_duplicate_station_password_or_skip_confirmation(self):
        station = (self.root / "password.scrypt").read_bytes()
        for entries in (["fixture password"] * 2, ["different", "typo"], [""] * 2):
            with self.subTest(entries=entries), patch.object(install_access, "getpass", side_effect=entries):
                with self.assertRaises(SystemExit):
                    install_access.viewing_verifier(station, station, separate=True)

    def test_sessions_expire_reject_tampering_and_revoke_after_password_rotation(self):
        token = self.verifier.new_session(now=1000)
        header = COOKIE + "=" + token
        self.assertTrue(self.verifier.session_valid(header, now=1001))
        self.assertFalse(self.verifier.session_valid(header, now=1000 + 7 * 86400))
        self.assertFalse(self.verifier.session_valid(header[:-1] + ("0" if header[-1] != "0" else "1"), now=1001))
        self.write_password("another fixture")
        self.assertFalse(self.verifier.session_valid(header, now=1001))

    def test_form_login_sets_a_secure_session_and_rejects_cross_origin_and_internal_user(self):
        server = Server(("127.0.0.1", 0), self.verifier)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        url = "http://127.0.0.1:" + str(server.server_port)
        def post(username, password, origin=PUBLIC_ORIGIN):
            request = urllib.request.Request(url + "/login", json.dumps({"username":username,"password":password}).encode(),
                                             {"Content-Type":"application/json","Origin":origin})
            try:return urllib.request.urlopen(request)
            except urllib.error.HTTPError as e:return e
        try:
            with post("station", "fixture password") as response:
                self.assertEqual(response.status, 200)
                cookie = response.headers["Set-Cookie"]
                for flag in ["HttpOnly", "Secure", "SameSite=Strict", "Max-Age=604800"]:
                    self.assertIn(flag,cookie)
            with urllib.request.urlopen(urllib.request.Request(url + "/check", headers={"Cookie":cookie.split(";",1)[0]})) as response:
                self.assertEqual(response.status,204)
            for username, password, origin, expected in [("bird", "fixture password", PUBLIC_ORIGIN,401),
                ("station","fixture password","https://elsewhere.example",403),
                ("__check__","fixture-check-token-with-at-least-32-characters",PUBLIC_ORIGIN,401)]:
                with post(username,password,origin) as response:self.assertEqual(response.code,expected)
        finally:
            server.shutdown();server.server_close();thread.join()

    def test_password_rotation_revokes_cached_credentials_and_missing_verifier_fails_closed(self):
        credential = basic("station", "fixture password")
        self.assertEqual(self.verifier.authorize(credential), 204)
        self.write_password("new fixture password")
        self.assertEqual(self.verifier.authorize(credential), 401)
        self.assertEqual(self.verifier.authorize(basic("station", "new fixture password")), 204)
        (self.root / "password.scrypt").unlink()
        self.assertEqual(self.verifier.authorize(basic("station", "new fixture password")), 503)

    def test_failed_attempt_budget_and_recovery_do_not_lock_out_cached_valid_user(self):
        valid = basic("station", "fixture password")
        self.assertEqual(self.verifier.authorize(valid), 204)
        for _ in range(20):
            self.assertEqual(self.verifier.authorize(basic("station", "wrong")), 401)
        self.assertEqual(self.verifier.authorize(basic("station", "wrong")), 403)
        self.assertEqual(self.verifier.authorize(valid), 204)
        self.now = 61
        self.assertEqual(self.verifier.authorize(basic("station", "wrong")), 401)

    def test_http_challenge_contains_no_credentials_or_cached_response(self):
        server = Server(("127.0.0.1", 0), self.verifier)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        url = "http://127.0.0.1:" + str(server.server_port) + "/check"
        try:
            with self.assertRaises(urllib.error.HTTPError) as denied:
                urllib.request.urlopen(url)
            self.assertEqual(denied.exception.code, 401)
            self.assertIsNone(denied.exception.headers.get("WWW-Authenticate"))
            self.assertEqual(denied.exception.headers["Cache-Control"], "no-store")
            request = urllib.request.Request(url, headers={"Authorization": basic("station", "fixture password")})
            with urllib.request.urlopen(request) as response:
                self.assertEqual(response.status, 204)
                self.assertEqual(response.read(), b"")
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()

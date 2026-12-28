"""Loopback password and signed-session verifier for Bird Atlas's public gateway."""
import base64
from collections import OrderedDict, deque
import hashlib
import hmac
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import threading
import time
import secrets

CONFIG = Path(os.environ.get("BIRD_ATLAS_ACCESS_CONFIG", Path.home() / ".config/bird-atlas-access"))
USERNAME = "station"
COOKIE = "bird_atlas_session"
SESSION_SECONDS = 7 * 86400
PUBLIC_ORIGIN = os.environ.get("BIRD_ATLAS_PUBLIC_ORIGIN", "https://atlas.example.invalid")
VIEW_ONLY = b"viewer-v1:"


def decode_verifier(stored):
    """The optional online viewing mode travels atomically with its salted hash."""
    salt, digest = (bytes.fromhex(value.decode("ascii"))
                    for value in stored.removeprefix(VIEW_ONLY).split(b":"))
    if len(salt) != 16 or len(digest) != 32:
        raise ValueError("Invalid password verifier")
    return salt, digest


class Verifier:
    def __init__(self, directory=CONFIG, clock=time.monotonic):
        self.directory, self.clock = Path(directory), clock
        self.lock = threading.Lock()
        self.cache, self.failures = OrderedDict(), deque()

    def authorize(self, header):
        try:
            stored = (self.directory / "password.scrypt").read_bytes().strip()
            checker = (self.directory / "check-token").read_bytes().strip()
            salt, expected = decode_verifier(stored)
            if len(checker) < 32:
                raise ValueError
        except (OSError, ValueError):
            return 503  # Missing/malformed configuration fails closed.
        if not isinstance(header, str) or not header.startswith("Basic ") or len(header) > 1024:
            return 401
        try:
            username, password = base64.b64decode(header[6:], validate=True).split(b":", 1)
        except (ValueError, TypeError):
            return 401
        if username == b"__check__":
            return 204 if hmac.compare_digest(password, checker) else 401
        key = hashlib.sha256(stored + b"\0" + header.encode()).digest()
        now = self.clock()
        with self.lock:
            if self.cache.get(key, 0) > now:
                self.cache.move_to_end(key)
                return 204
            while self.failures and self.failures[0] < now - 60:
                self.failures.popleft()
            if len(self.failures) >= 20:
                return 403
            valid = (username == USERNAME.encode() and 0 < len(password) <= 256 and hmac.compare_digest(
                expected, hashlib.scrypt(password, salt=salt, n=16384, r=8, p=1, dklen=32)))
            if not valid:
                self.failures.append(now)
                return 401
            self.cache[key] = now + 300
            while len(self.cache) > 128:
                self.cache.popitem(last=False)
            return 204

    def session_signature(self, payload):
        secret = (self.directory / "check-token").read_bytes().strip()
        verifier = (self.directory / "password.scrypt").read_bytes().strip()
        decode_verifier(verifier)
        if len(secret) < 32:
            raise ValueError("Invalid signing key")
        context = b"bird-atlas-view-session-v1\0" + USERNAME.encode() + b"\0" + verifier + b"\0" + payload.encode()
        return hmac.new(secret, context, hashlib.sha256).hexdigest()

    def new_session(self, now=None):
        now = time.time() if now is None else now
        payload = "v1." + str(int(now) + SESSION_SECONDS) + "." + secrets.token_hex(16)
        return payload + "." + self.session_signature(payload)

    def session_valid(self, header, now=None):
        now = time.time() if now is None else now
        try:
            if len(header) > 4096:
                return False
            cookies = SimpleCookie(header)
            token = cookies[COOKIE].value
            version, expiry, nonce, signature = token.split(".")
            if version != "v1" or len(nonce) != 32 or len(signature) != 64 or not now < int(expiry) <= now + SESSION_SECONDS + 60:
                return False
            return hmac.compare_digest(signature, self.session_signature(".".join([version, expiry, nonce])))
        except (OSError, ValueError, KeyError, CookieError):
            return False


class Handler(BaseHTTPRequestHandler):
    timeout = 5
    server_version = "BirdAtlasAccess"
    sys_version = ""

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path != "/check":
            return self.reply(404)
        status = 204 if self.server.verifier.session_valid(self.headers.get("Cookie", "")) else self.server.verifier.authorize(self.headers.get("Authorization", ""))
        self.reply(status)

    def reply(self, status, payload=None, cookie=None):
        body = json.dumps(payload).encode() if payload is not None else b""
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Robots-Tag", "noindex, nofollow, noarchive")
        if status in (403, 429):
            self.send_header("Retry-After", "60")
        if payload is not None:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD" and body:
            self.wfile.write(body)

    def do_POST(self):
        if self.path not in ("/login", "/logout"):
            return self.reply(404)
        if self.headers.get("Origin") != PUBLIC_ORIGIN:
            return self.reply(403, {"error": "Open the Bird Atlas sign-in page to continue."})
        if self.path == "/logout":
            return self.reply(200, {"ok": True}, COOKIE + "=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Strict")
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if self.headers.get_content_type() != "application/json" or not 0 < size <= 2048:
                return self.reply(400, {"error": "Enter your password."})
            body = json.loads(self.rfile.read(size))
            username, password = body.get("username", USERNAME), body.get("password")
            if not isinstance(username, str) or not isinstance(password, str) or len(username) > 64 or len(password) > 256 or username != USERNAME:
                return self.reply(401, {"error": "Check your password."})
            credential = "Basic " + base64.b64encode((username + ":" + password).encode()).decode()
            status = self.server.verifier.authorize(credential)
            if status == 403:
                return self.reply(429, {"error": "Too many attempts. Try again in a minute."})
            if status != 204:
                return self.reply(status, {"error": "Sign-in is temporarily unavailable." if status == 503 else "Check your password."})
            token = self.server.verifier.new_session()
        except (OSError, ValueError, TypeError, AttributeError, UnicodeError):
            return self.reply(400, {"error": "Enter your password."})
        self.reply(200, {"ok": True}, COOKIE + "=" + token + "; Path=/; Max-Age=" + str(SESSION_SECONDS) + "; HttpOnly; Secure; SameSite=Strict")

    do_HEAD = do_GET


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address=("127.0.0.1", 8799), verifier=None):
        self.verifier = verifier or Verifier()
        self.slots = threading.BoundedSemaphore(32)
        super().__init__(address, Handler)

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


if __name__ == "__main__":
    os.umask(0o077)
    with Server() as server:
        server.serve_forever()

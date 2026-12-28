"""Explicit, authenticated native microphone listening with bounded pause leases."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import select
import subprocess
import threading
import time
from urllib.parse import urlsplit

from auto_capture import discover
from detector_settings import password_authorization
from portal_presence import Leases, live_state_path

LOCK = threading.Lock()
TICKETS = {}
ACTIVE = {}
PREFIX = '/api/live'


def response(handler, code, value):
    return handler.send(code, 'application/json', json.dumps(value).encode())


def post(handler):
    if not handler.local_host() or handler.headers.get('Origin') != 'http://' + handler.headers.get('Host', ''):
        return handler.send_error(403)
    if not getattr(handler, 'trusted_settings_link', lambda: False)():
        denied = password_authorization(handler.headers, required=True)
        if denied:
            return response(handler, denied[0], {'error': denied[1]})
    try:
        size = int(handler.headers.get('Content-Length', '0'))
        if handler.headers.get_content_type() != 'application/json' or not 0 < size <= 512:
            raise ValueError('Expected a small live-feed request.')
        body = json.loads(handler.rfile.read(size))
        if not isinstance(body, dict) or body.get('id') != 'primary':
            raise ValueError('Choose the station microphone.')
        with LOCK:
            now = time.monotonic()
            for token in list(TICKETS):
                if TICKETS[token] < now:
                    del TICKETS[token]
            if handler.path == PREFIX + '/stop':
                token = body.get('token')
                if isinstance(token, str):
                    TICKETS.pop(token, None)
                    if token in ACTIVE:
                        ACTIVE[token].set()
                return response(handler, 200, {'stopped': True})
            if handler.path != PREFIX + '/listen':
                return handler.send_error(404)
            discover()
            if len(TICKETS) >= 16:
                return response(handler, 429, {'error': 'Too many live-feed requests. Wait a minute.'})
            token = secrets.token_urlsafe(24)
            TICKETS[token] = now + 45
        return response(handler, 200, {'url': PREFIX + '/live/' + token})
    except (ValueError, TypeError, OSError, subprocess.SubprocessError) as error:
        return response(handler, 400, {'error': str(error)[:200]})


@contextmanager
def microphone(token):
    with LOCK:
        expires = TICKETS.pop(token, 0)
        if expires < time.monotonic():
            raise ValueError('Live feed link expired. Press Live feed again.')
        stopped = threading.Event()
        ACTIVE[token] = stopped
    path = live_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    session = secrets.token_hex(16)
    leases = Leases(path)
    player = lock = None
    user = pwd.getpwuid(os.getuid()).pw_name
    unit = 'bird-atlas-recorder@' + user + '.service'
    try:
        lock = path.with_name('live-capture.lock').open('a')
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('The station already has a live listener. Stop that feed first.')
        if subprocess.run(['systemctl', 'is-active', '--quiet', 'bird-atlas-portal-priority@' + user + '.service'],
                          timeout=4).returncode:
            raise ValueError('The live-feed pause controller is unavailable.')
        leases.change(session, True, True)
        # The existing controller owns orderly stop/resume. Never open ALSA
        # while the recorder might still hold the device.
        deadline = time.monotonic() + 35
        while not stopped.is_set():
            state = subprocess.check_output(['systemctl', 'show', unit, '-p', 'ActiveState', '--value'],
                                            text=True, timeout=4).strip()
            if state in ('inactive', 'failed'):
                break
            if time.monotonic() >= deadline:
                raise ValueError('The recorder is still closing. Try Live feed again.')
            stopped.wait(.25)
        if stopped.is_set():
            raise ValueError('Live feed canceled.')
        selected = discover()
        source = f'plughw:CARD={selected.card},DEV={selected.device}'
        # FFmpeg's ALSA reader negotiates 64-frame periods on the Codec Zero.
        # Its busy polling falls behind real time on the Zero 2 W. Let ALSA's
        # plug conversion produce the wire format, with 20 ms capture periods
        # and a bounded 200 ms buffer instead of silently dropping overruns.
        player = subprocess.Popen(['arecord', '-q', '--fatal-errors', '-D', source,
                                   '-t', 'raw', '-f', 'S16_BE', '-r', '24000', '-c', '1',
                                   '--period-time=20000', '--buffer-time=200000'],
                                  stdout=subprocess.PIPE, bufsize=0)
        yield stopped, player.stdout, lambda: leases.change(session, True, True)
    finally:
        if player:
            if player.poll() is None:
                player.terminate()
                try:
                    player.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    player.kill(); player.wait()
            player.stdout.close()
        try:
            leases.change(session, False, True)
        finally:
            if lock:
                lock.close()
        with LOCK:
            ACTIVE.pop(token, None)


def get(handler):
    path = urlsplit(handler.path).path
    if path == PREFIX + '/settings':
        try:
            selected = discover()
            inputs = [{'id': 'primary', 'name': selected.source()['name'], 'connected': True, 'saved': {}, 'restricted': False}]
        except (OSError, ValueError, subprocess.SubprocessError):
            inputs = []
        return response(handler, 200, inputs)
    match = re.fullmatch(PREFIX + r'/live/([A-Za-z0-9_-]{32})', path)
    if not match:
        return handler.send_error(404)
    started = False
    try:
        with microphone(match[1]) as (stopped, stream, renew):
            if not select.select([stream], [], [], 5)[0] or not (chunk := stream.read(4096)):
                raise ValueError('Microphone audio is unavailable.')
            handler.send_response(200)
            handler.send_header('Content-Type', 'audio/L16; rate=24000; channels=1')
            handler.send_header('Cache-Control', 'no-store')
            handler.send_header('Connection', 'close')
            handler.end_headers()
            handler.close_connection = True
            started, next_renewal, last_audio = True, time.monotonic() + 15, time.monotonic()
            while not stopped.is_set():
                if chunk:
                    handler.wfile.write(chunk)
                    last_audio = time.monotonic()
                chunk = b""
                if time.monotonic() >= next_renewal:
                    renew(); next_renewal = time.monotonic() + 15
                if not select.select([stream], [], [], 1)[0]:
                    if time.monotonic() - last_audio > 10:
                        break
                    continue
                chunk = stream.read(4096)
                if not chunk:
                    break
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        if not started:
            return response(handler, 409, {'error': str(error)[:200]})

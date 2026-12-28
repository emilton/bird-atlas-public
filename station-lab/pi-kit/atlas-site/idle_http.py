"""Let a socket-activated WLAN worker exit safely between visits."""
from http.server import ThreadingHTTPServer
import math
import os
import threading
import time


class IdleHTTPServer(ThreadingHTTPServer):
    # server_close waits for accepted connections, including a download that
    # arrives just as idle shutdown begins. systemd retains the listener.
    daemon_threads = False

    def __init__(self, *args, **kwargs):
        self.idle_seconds = float(os.environ.get('BIRD_ATLAS_WEB_IDLE_SECONDS', '120'))
        if not math.isfinite(self.idle_seconds) or self.idle_seconds < 0:
            raise ValueError('Website idle timeout must be finite and nonnegative.')
        self._activity_lock = threading.Lock()
        self._last_activity = time.monotonic()
        self._connections = 0
        self._idle_closing = False
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        with self._activity_lock:
            self._connections += 1
            self._last_activity = time.monotonic()
        try:
            return super().process_request(request, client_address)
        except BaseException:
            self._connection_finished()
            raise

    def process_request_thread(self, request, client_address):
        try:
            return super().process_request_thread(request, client_address)
        finally:
            self._connection_finished()

    def _connection_finished(self):
        with self._activity_lock:
            self._connections -= 1
            self._last_activity = time.monotonic()

    def _visit_active(self):
        from portal_presence import Leases
        snapshot = Leases().read_if_available()
        return snapshot is None or snapshot['paused']

    def service_actions(self):
        # The ordinary private/USB listener retains its previous lifecycle.
        # portal.py sets usb=False only for the inherited WLAN socket.
        if getattr(self, 'usb', True) or not self.idle_seconds or self._idle_closing:
            return
        with self._activity_lock:
            if self._connections or time.monotonic() - self._last_activity < self.idle_seconds:
                return
        if self._visit_active():
            return
        self._idle_closing = True
        # BaseServer.shutdown must run outside the serve_forever thread.
        threading.Thread(target=self.shutdown, name='bird-atlas-web-idle', daemon=True).start()

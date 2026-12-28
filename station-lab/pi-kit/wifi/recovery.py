"""Restore a lost local network without interrupting an active setup hotspot."""


class Recovery:
    def __init__(self, now, has_home):
        self.fallback_at = now + (50 if has_home else 8)

    def defer(self, now):
        self.fallback_at = now + 20

    def action(self, now, mode, pending=False):
        if mode == "home":
            self.fallback_at = now + 35
        elif mode != "hotspot" and not pending and now >= self.fallback_at:
            self.fallback_at = now + 20
            return "hotspot"
        return None


class HomeRetry:
    """Retry saved Wi-Fi only after a long, verified empty setup interval."""

    AP_GRACE = 120
    EMPTY_GRACE = 60
    BACKOFF = 300

    def __init__(self):
        self.ap_since = None
        self.empty_since = None
        self.retry_after = 0

    def ready(self, now, mode, *, has_home, clients=None, pending=False):
        if mode != 'hotspot':
            self.ap_since = self.empty_since = None
            return False
        if self.ap_since is None:
            self.ap_since = now
        # bool, missing, failed or malformed counts must never mean zero.
        if not has_home or pending or type(clients) is not int or clients != 0:
            self.empty_since = None
            return False
        if self.empty_since is None:
            self.empty_since = now
        return now >= max(self.ap_since + self.AP_GRACE,
                          self.empty_since + self.EMPTY_GRACE,
                          self.retry_after)

    def attempted(self, now):
        self.retry_after = now + self.BACKOFF
        self.empty_since = None

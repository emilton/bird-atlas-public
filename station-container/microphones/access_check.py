"""Owner-only credential for native verification of the protected loopback gateway."""
import base64
from pathlib import Path
from urllib.parse import urlsplit


def verification_headers(url):
    target = urlsplit(url)
    if target.scheme != "http" or target.hostname != "127.0.0.1" or target.port != 8798 or not target.path.startswith("/live/"):
        return {}
    try:
        token = (Path.home() / ".config/bird-atlas-access/check-token").read_bytes().strip()
    except FileNotFoundError:
        return {}
    return {"Authorization": "Basic " + base64.b64encode(b"__check__:" + token).decode()}

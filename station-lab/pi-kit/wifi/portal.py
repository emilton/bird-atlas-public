"""Serve station Settings over the setup hotspot, the local WLAN, and the existing USB tunnel."""
import base64
import html
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import socket
import sys
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(Path.home()/".local/share/bird-atlas-site/current"))
from server import SITE, StationHandler, ThreadingHTTPServer
from detector_settings import PORT, password_authorization

SETTINGS = "/birds/atlas/settings.html"
SETUP = "/setup"
RUN = Path("/run/bird-atlas-wifi")


def state():
    try:
        return json.loads((RUN / "status.json").read_text())
    except (OSError, ValueError):
        return {"mode":"waiting", "networks":[], "message":""}


def request_change(data):
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as sock:
        sock.settimeout(25)
        sock.connect(str(RUN / "control"))
        sock.sendall(json.dumps(data).encode()+b"\n")
        return json.loads(sock.makefile("rb").readline(4096))


class Portal(StationHandler):
    def setup_link(self):
        return (not self.server.usb and self.connection.getsockname()[0] == "192.168.4.1"
                and state()["mode"] == "hotspot")

    def local_host(self):
        if self.server.usb:
            return super().local_host()
        address = self.connection.getsockname()[0]
        host = self.headers.get("Host", "").lower()
        hostname = socket.gethostname().removesuffix('.local') + '.local'
        return host in {name+port for name in ("birdatlas.local",hostname,address) for port in ("",":80")}

    def local_peer(self):
        if self.server.usb:
            return True
        # Limit the listener to the directly attached WLAN, even on a routed LAN.
        try:
            mask = socket.inet_ntoa(fcntl.ioctl(self.connection, 0x891b, b"wlan0".ljust(256,b"\0"))[20:24])
            address = self.connection.getsockname()[0]
            return ipaddress.IPv4Address(self.client_address[0]) in ipaddress.IPv4Network((address,mask),strict=False)
        except (OSError, ValueError):
            return False

    def respond(self, code, mime, body, head=False):
        self.send_response(code)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-Frame-Options","DENY")
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def serve_page(self, head):
        if not self.local_peer():
            return self.send_error(403)
        path = urlsplit(self.path).path
        probe = path in ("/hotspot-detect.html","/library/test/success.html","/generate_204",
                         "/gen_204","/connecttest.txt","/ncsi.txt","/canonical.html","/success.txt")
        if not self.server.usb and (not self.local_host() or probe):
            if state()["mode"] != "hotspot":
                return self.send_error(403)
            self.send_response(302)
            self.send_header("Location","http://192.168.4.1"+SETUP)
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            return
        if not self.local_host():
            return self.send_error(403)
        import native_web
        if native_web.guard(self, head):
            return
        if path == "/":
            self.send_response(302)
            self.send_header("Location", SETUP if self.setup_link() else "/birds/")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path in (SETUP, SETUP + "/"):
            station_url = "http://" + socket.gethostname().removesuffix('.local') + ".local/"
            page = (HERE / "setup.html").read_text().replace("http://garden.local/", html.escape(station_url, quote=True))
            return self.respond(200, "text/html; charset=utf-8", page.encode(), head)
        if path == "/api/wifi":
            data = state()
            from native_push import public_origin
            try:
                origin = public_origin()
            except (OSError, ValueError):
                origin = ''
            data['phoneAlertsUrl'] = origin + '/birds/atlas/settings.html#push-settings' if origin else ''
            data["stationName"] = socket.gethostname().removesuffix('.local')
            data["stationUrl"] = "http://" + data["stationName"] + ".local"
            data["ownerRequired"] = False
            data["settingsPasswordRequired"] = not self.trusted_settings_link()
            return self.respond(200,"application/json",json.dumps(data).encode(),head)
        if path == "/wifi-setup.js":
            return self.respond(200,"text/javascript; charset=utf-8",(HERE/"wifi.js").read_bytes(),head)
        if path == SETTINGS:
            source = (SITE/"atlas/settings.html").read_text()
            source = source.replace("<title>Detector settings", "<title>Station settings", 1)
            source = source.replace("<h1>Detector settings</h1>", "<h1>Station settings</h1>")
            source = source.replace("Saved settings take effect", "Detector changes take effect")
            source = source.replace('<form id="profile">', (HERE/"wifi.html").read_text()+'<form id="profile">', 1)
            return self.respond(200,"text/html; charset=utf-8",source.encode(),head)
        return super().serve_page(head)

    def trusted_settings_link(self):
        import native_web
        return self.server.usb or self.setup_link() or native_web.signed_in(self)

    def requires_settings_password(self):
        return not self.trusted_settings_link()

    def do_POST(self):
        if not self.local_peer() or not self.local_host() or self.headers.get("Origin") != "http://"+self.headers["Host"]:
            return self.send_error(403)
        if self.path in ('/auth/login', '/auth/logout'):
            import native_web
            return native_web.login(self)
        if self.path in ("/api/portal/presence", "/api/detector", "/api/thermal", "/api/capture/settings", "/api/station/reset") or self.path.startswith(("/api/live/", "/api/push/")):
            return super().do_POST()
        if self.path not in ("/api/wifi/join", "/api/station/name"):
            return self.send_error(404)
        if self.path == "/api/wifi/join" and state()["mode"] not in {"hotspot", "home"}:
            return self.respond(409,"application/json",b'{"error":"Wait for the current network change to finish."}')
        if not self.trusted_settings_link():
            denied = password_authorization(self.headers, required=True)
            if denied:
                return self.respond(denied[0], "application/json", json.dumps({"error":denied[1]}).encode())
        try:
            size = int(self.headers.get("Content-Length","0"))
            if not 0 < size <= 2048 or self.headers.get_content_type() != "application/json":
                raise ValueError
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload,dict):
                raise ValueError
            payload.update(op="rename" if self.path == "/api/station/name" else "join",
                           local=True,setup=self.setup_link())
            result = request_change(payload)
        except (TypeError,ValueError):
            result = {"error":"Enter a station name." if self.path == "/api/station/name" else "Enter a network name and password."}
        except OSError:
            result = {"error":"The radio is busy. Please try again shortly."}
        return self.respond(202 if result.get("ok") else 400,"application/json",json.dumps(result).encode())


if __name__ == "__main__":
    usb = sys.argv[1:] == ["--usb"]
    with ThreadingHTTPServer(("127.0.0.1",PORT) if usb else ("",80),Portal,bind_and_activate=usb) as server:
        server.usb = usb
        if not usb:
            if os.getenv("LISTEN_PID") != str(os.getpid()) or os.getenv("LISTEN_FDS") != "1":
                sys.exit("Start the WLAN listener through its systemd socket.")
            server.socket.close()
            server.socket = socket.socket(fileno=3)
            server.server_name,server.server_port = "birdatlas.local",80
        server.serve_forever()

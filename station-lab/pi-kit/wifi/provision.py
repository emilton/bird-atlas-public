"""Create this device's stable hotspot credentials and printable label."""
import json
import os
from pathlib import Path
import secrets
import socket
import string

DATA = Path("/var/lib/bird-atlas-wifi")
PRIVATE = DATA / "device.json"


def credentials():
    """Assign an independent password only when setting up a new station."""
    DATA.mkdir(mode=0o700, exist_ok=True)
    if not PRIVATE.exists():
        alphabet = string.ascii_letters + string.digits
        keys = {"password": "".join(secrets.choice(alphabet) for _ in range(20)),
                "owner": secrets.token_hex(6)}
        with PRIVATE.with_suffix(".new").open("w") as out:
            os.chmod(out.name, 0o600)
            json.dump(keys, out)
        PRIVATE.with_suffix(".new").replace(PRIVATE)
    return json.loads(PRIVATE.read_text())


def label():
    import qrcode
    from PIL import Image, ImageDraw, ImageFont

    keys = credentials()
    code = qrcode.QRCode(box_size=10, border=4)
    code.add_data(f"WIFI:T:WPA;S:BirdAtlas;P:{keys['password']};;")
    code.make()
    qr = code.make_image().convert("RGB")
    name = socket.gethostname().removesuffix('.local')
    url = "http://" + name + ".local/"
    web_code = qrcode.QRCode(box_size=10, border=4)
    web_code.add_data(url)
    web_code.make()
    web_qr = web_code.make_image().convert("RGB")
    column = max(360, qr.width + 30, web_qr.width + 30)
    width = column * 2
    bottom = max(qr.height, web_qr.height) + 144
    canvas = Image.new("RGB", (width, bottom + 260), "white")
    draw = ImageDraw.Draw(canvas)
    def line(y, txt, size, x=None):
        draw.text((width//2 if x is None else x, y), txt, font=ImageFont.load_default(size=size), fill="black", anchor="mt")
    line(14, "Bird Atlas Wi-Fi setup", 35)
    line(62, "Plug in and wait for BirdAtlas Wi-Fi.", 23)
    line(103, "1. Join BirdAtlas", 24, column//2)
    line(103, "2. Open your birds", 24, column+column//2)
    canvas.paste(qr, ((column-qr.width)//2, 140))
    canvas.paste(web_qr, (column+(column-web_qr.width)//2, 140))
    line(bottom, url, 30)
    line(bottom+43, "Wi-Fi password  " + keys["password"], 22)
    line(bottom+80, "Use your separate station password to sign in.", 22)
    line(bottom+119, "Choose home Wi-Fi on the welcome page, or use BirdAtlas directly.", 20)
    line(bottom+152, "After joining home Wi-Fi, reconnect your phone to that network.", 20)
    line(bottom+185, "If setup fails, scan the first QR again. Your saved birds stay safe.", 20)
    canvas.save(DATA / "setup.png")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hostname', help='Set the gift hostname before printing its label, e.g. garden')
    args = parser.parse_args()
    if args.hostname:
        from network import Radio
        Radio().rename(args.hostname)
    label()

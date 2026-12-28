"""Export generated Environmental artwork into the atlas and portable emoji pack.

Animal illustrations are shared category portraits, not species identification
plates. Rebuilds use the checked-in masters; they do not call an image API.
"""
import html
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ART = HERE / "environmental"
MASTERS = ART / "masters"


def build(inline_color, monochrome):
    entries = json.loads((HERE.parent / "field-guide/data/environmental.json").read_text())["entries"]
    from environmental import load_entries
    articles = list(load_entries().values())
    known = {row["code"] for row in entries}
    entries += [row for row in articles if row["code"] not in known]
    kinds = sorted({row["icon"] for row in entries})
    missing = [kind for kind in kinds if not (MASTERS / (kind + ".png")).is_file()]
    if missing:
        raise ValueError("Missing finished Environmental masters: " + ", ".join(missing))
    icons = {}
    for kind in kinds:
        with Image.open(MASTERS / (kind + ".png")) as source:
            if source.mode != "RGBA" or source.getchannel("A").getextrema() != (0, 255):
                raise ValueError(kind + ": expected genuine transparent RGBA artwork")
            # Ordinary size exports preserve the generated artwork and alpha.
            portrait = Image.new("RGBA", (256, 256))
            image = source.copy()
            image.thumbnail((256, 256), Image.Resampling.LANCZOS)
            portrait.alpha_composite(image, ((256 - image.width) // 2, (256 - image.height) // 2))
            icons[kind] = portrait
    for row in entries:
        code, portrait = row["code"], icons[row["icon"]]
        portrait.save(HERE / "web" / f"{code}-256.png", optimize=True)
        inline_color(portrait).save(HERE / "web" / f"{code}-32.png", optimize=True)
        for size in (16, 32):
            glyph = monochrome(portrait, size)
            glyph.save(HERE / "oled" / f"{code}-{size}.png", optimize=True)
            (HERE / "oled" / f"{code}-{size}.bin").write_bytes(glyph.tobytes())
    sheet = Image.new("RGB", (1200, ((len(kinds) + 5) // 6) * 220), "#f7f4ec")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=15)
    for i, kind in enumerate(kinds):
        x, y = i % 6 * 200, i // 6 * 220
        portrait = icons[kind].resize((176, 176), Image.Resampling.LANCZOS)
        sheet.paste(portrait, (x + 12, y + 5), portrait)
        draw.text((x + 12, y + 188), kind, fill="#34362c", font=font)
        # A real inline-size preview alongside the heading portrait.
        small = inline_color(icons[kind])
        sheet.paste(small, (x + 150, y + 184), small)
    sheet.save(ART / "preview.png", optimize=True)
    oled_sheet = Image.new("RGB", (1440, ((len(kinds) + 5) // 6) * 196), "#f7f4ec")
    oled_draw = ImageDraw.Draw(oled_sheet)
    first_code = {kind: next(row["code"] for row in entries if row["icon"] == kind) for kind in kinds}
    for i, kind in enumerate(kinds):
        x, y = i % 6 * 240, i // 6 * 196
        for size, offset in ((16, 8), (32, 88)):
            path = HERE / "oled" / f"{first_code[kind]}-{size}.png"
            with Image.open(path) as glyph:
                raw = path.with_suffix(".bin").read_bytes()
                if (glyph.mode != "1" or len(raw) != size * size // 8 or
                        Image.frombytes("1", (size, size), raw).tobytes() != glyph.tobytes()):
                    raise ValueError("Invalid Environmental OLED export: " + str(path))
                oled_sheet.paste(glyph.convert("RGB").resize((size * 4, size * 4), Image.Resampling.NEAREST), (x + offset, y + 8))
        oled_draw.text((x + 8, y + 147), kind + " · 16 / 32 px", font=font, fill="#34362c")
    oled_sheet.save(ART / "oled-preview.png", optimize=True)
    esc = html.escape
    rows = "".join(
        f'<tr><th>{esc(r["commonName"])}</th><td>{esc(r["category"])}</td>'
        f'<td><img src="../web/{r["code"]}-256.png" width="80" height="80" alt=""></td>'
        f'<td><img src="../web/{r["code"]}-32.png" width="32" height="32" alt=""></td>'
        f'<td class="oled"><img src="../oled/{r["code"]}-32.png" width="32" height="32" alt=""></td></tr>'
        for r in articles)
    (HERE / "comparison/environmental.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Environmental emoji · Bird Atlas</title><style>'
        'body{max-width:64rem;margin:2rem auto;padding:1rem;background:#f7f4ec;color:#34362c;font:16px system-ui}'
        'table{width:100%;border-collapse:collapse}th,td{padding:.5rem;text-align:left;border-bottom:1px solid #ccc}'
        'img{vertical-align:middle}.oled{background:#000}</style><h1>Environmental emoji</h1>'
        '<p>22 Environmental articles covering 99 model labels. Generated with the built-in image generator, '
        'using the bird portraits as the style reference. '
        'Related animals share category portraits, not species identification plates. Original artwork: CC0.</p>'
        '<table><thead><tr><th>Entry</th><th>Category</th><th>Portrait</th><th>Inline</th><th>OLED</th></tr></thead>'
        + rows + '</table></html>')
    return {r["code"]: {"name": r["commonName"], "illustrator": "Bird Atlas · built-in image generator",
                        "license": "CC0 1.0", "licenseURL": "https://creativecommons.org/publicdomain/zero/1.0/",
                        "source": f'environmental/masters/{r["icon"]}.png', "sharedIconFamily": r["icon"],
                        "subjectReference": None}
            for r in entries}


if __name__ == "__main__":
    from build_pack import inline_color, monochrome
    credits = build(inline_color, monochrome)
    print(f"Exported {len(credits)} Environmental emoji and OLED bitmaps from finished illustrated masters.")

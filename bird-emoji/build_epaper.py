"""Build the native 104-pixel, one-bit portraits for the Waveshare panel.

Only the artwork build needs NumPy. The display package uses the finished
PNGs. From the project root run python3 -B bird-emoji/build_epaper.py.
"""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

HERE = Path(__file__).resolve().parent
SIZE = 104
# Eight hand-drawn OLED designs have neither an e-paper master nor an
# entry in display-eyes.json. These points are percentages of the canvas.
EXTRA_EYES = {
    "amewoo": [(59, 22)], "redcro": [(41, 25)], "ameavo": [(53, 18)],
    "whiibi": [(57, 17)], "razorb": [(52, 20)], "hoomer": [(41, 36)],
    "eargre": [(40, 29)], "kineid": [(40, 22)],
}


def extremum(channel, kernel, width=5):
    return np.asarray(Image.fromarray(channel.astype('uint8')).filter(kernel(width)),
                      dtype=np.int16)


def shrink(field):
    return np.asarray(Image.fromarray(field.astype('float32')).resize(
        (SIZE, SIZE), Image.Resampling.LANCZOS))


def mark_eyes(black, light, points):
    """Find the original glint close to each reviewed eye, including owl pairs."""
    # The outline of a dark eye would vanish against a black cap. Leave a
    # sliver of reflected light only when most of its surroundings are dark.
    y, x = np.indices(black.shape)
    blurred = np.asarray(Image.fromarray(light.astype('float32')).convert('L')
                         .filter(ImageFilter.GaussianBlur(2)))
    for left, top in points:
        dx = x + .5 - left * SIZE / 100
        dy = y + .5 - top * SIZE / 100
        distance = dx**2 + dy**2
        score = light - blurred - distance * 2.5
        cy, cx = np.unravel_index(np.argmax(np.where(distance < 26, score, -1000)), score.shape)
        if score[cy, cx] < 64:
            cx = int(left * SIZE / 100)
            cy = int(top * SIZE / 100)
        # Most illustrated eyes have the highlight at their upper left.
        rx, ry = x - cx - 1, y - cy - 1
        r2 = rx**2 + ry**2
        nearby = (r2 >= 14) & (r2 < 36)
        if black[nearby].mean() > .65:
            black[(r2 >= 14) & (r2 <= 23) & ((rx >= 3) | (ry >= 2))] = False
        black[r2 <= 10] = True
        black[cy:cy + 2, cx:cx + 2] = False


def bird(source, eyes, code):
    """Resolve feather boundaries before putting black lines on the panel grid."""
    rgba = source.convert('RGBA')
    mask = np.asarray(rgba.getchannel('A')) >= 112
    rgb = np.asarray(rgba.convert('RGB').filter(ImageFilter.GaussianBlur(.85)), dtype=np.float32)
    lum = rgb @ np.array([.29, .59, .12], dtype=np.float32)
    # Bright colors that would print as dark gray need a distinct plane.
    value = .74 * lum + .26 * rgb.max(axis=2)
    inside = extremum(mask, ImageFilter.MinFilter, 9) > 0
    low, median, high = np.percentile(value[inside], [23, 50, 95])
    if median < 50:
        # Dark plumage can have a bright bill or a white wing patch. Keep
        # those while separating the darker layers by their own contrast.
        value = np.interp(value, [0, 38, 55, 90, 210, 255], [0, 41, 86, 153, 223, 255])
    elif high < 134:
        value = np.interp(value, [0, 34, max(68, high), 255], [0, 34, 147, 255])
    # Large white bodies still need their folded wing, bill and nape.
    pale = low > 155
    if pale:
        value = value - .25 * (rgb.max(axis=2) - rgb.min(axis=2))
    # Set the black and paper points for particularly light wing shadows,
    # closely patterned faces, and similar tones on adjacent feather groups.
    if code in {'ivogul', 'truswa', 'tunswa', 'rosgoo', 'snogoo', 'snoegr', 'greegr'}:
        dark, mid, paper, edge = 67, 106, 202, 10
    elif code in {'sursco', 'whwsco2', 'rewbla', 'comrav', 'larbun', 'wilsap', 'blkgui'}:
        dark, mid, paper, edge = 62, 90, 131, 25
    elif code in {'tuftit', 'whwdov', 'pipplo', 'buwwar', 'y00475', 'pinwar', 'buhvir', 'bcnher'}:
        dark, mid, paper, edge = 69, 102, 160, 22
    elif code in {'comnig', 'chwwid', 'easwpw1', 'brncre', 'amewig', 'eursta', 'lobmur', 'limpki'}:
        dark, mid, paper, edge = 58, 84, 126, 43
    elif pale:
        dark, mid, paper, edge = 65, 119, 177, 13
    else:
        dark, mid, paper, edge = 65, 95, 141, 29
    # Trace the darker side of each color boundary. Bring out transitions
    # between different hues that would disappear in plain luminance.
    fall = extremum(value, ImageFilter.MaxFilter) - value
    gap = value - extremum(value, ImageFilter.MinFilter)
    shade = rgb.min(axis=2)
    chroma = extremum(shade, ImageFilter.MaxFilter) - shade
    contour = (fall > edge) | ((chroma > 42) & (fall > 6))
    # Cut a slim highlight into adjacent dark feathers.
    rim = (gap > (10 if median < 50 else 15)) & (value < 87) & (fall < 14) & inside
    ink = ((value < dark) | contour) & ~rim & mask
    y, x = np.indices((SIZE, SIZE))
    black = shrink(ink) > .44
    # Distinct ink and shadow masks prevent broken lines at the edges
    # of the diagonal screen.
    band = (value >= dark) & (value < paper) & ~rim & mask
    dense = shrink(band & (value < mid)) > .49
    black |= (shrink(band) > .49) & np.where(dense, (x + y) % 3 != 0, (x + y) % 4 == 0)
    native = rgba.resize((SIZE, SIZE), Image.Resampling.LANCZOS)
    mark_eyes(black, np.asarray(native.convert('L'), dtype=float), eyes)
    outline = np.asarray(native.getchannel('A')) >= 112
    for axis in (0, 1):
        black |= outline & ~(np.roll(outline, 1, axis) & np.roll(outline, -1, axis))
    return Image.fromarray(~(black & outline))


def export(code, source, meta, eyes):
    original = HERE / 'epaper-masters' / f'{code}-104.png'
    if original.exists():
        return original.read_bytes()
    with Image.open(source) as art:
        if 'sharedIconFamily' in meta:
            from epaper_environmental import render
            result = render(meta['sharedIconFamily'], art)
        else:
            result = bird(art, eyes[code], code)
    output = BytesIO()
    result.save(output, format='PNG')
    return output.getvalue()


def build(destination):
    destination.mkdir(exist_ok=True, parents=True)
    eyes = {**EXTRA_EYES, **json.loads((HERE / 'display-eyes.json').read_text())}
    credits = json.loads((HERE / 'credits.json').read_text())
    manifest, rendered = {}, {}
    for source in sorted((HERE / 'web').glob('*-256.png')):
        code = source.name.removesuffix('-256.png')
        digest = sha256(source.read_bytes()).hexdigest()
        if digest not in rendered:
            data = export(code, source, credits[code], eyes)
            with Image.open(BytesIO(data)) as img:
                if (img.format, img.mode, img.size, img.getextrema()) != (
                        'PNG', '1', (SIZE, SIZE), (0, 255)):
                    raise ValueError(f'Invalid e-paper portrait for {code}')
            rendered[digest] = data
        data = rendered[digest]
        (destination / f'{code}-{SIZE}.png').write_bytes(data)
        manifest[code] = {'source': digest, 'portrait': sha256(data).hexdigest()}
    (destination / 'manifest.json').write_text(json.dumps(manifest, sort_keys=True, indent=2) + '\n')
    print(f'{len(manifest)} panel assets from {len(rendered)} distinct illustrations')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'epaper')
    build(parser.parse_args().output)

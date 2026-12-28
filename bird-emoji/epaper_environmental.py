"""Build one-bit Environmental illustrations from the 256 px color originals.

The shared families include pale insects and nearly black mammals. Each has
its own cutoffs for solid ink and bare paper. Only the narrow band between
the two cutoffs takes a diagonal screen.
"""
import numpy as np
from PIL import Image, ImageFilter


SIZE = 104

# Family -> black ceiling, white floor, contrast needed for an interior line.
# All three measurements refer to the 0–255 scale of the original artwork.
LEVELS = {
    "bee": (94, 117, 32),
    "chipmunk": (87, 122, 48),
    "coyote": (88, 118, 43),
    "cricket": (52, 61, 35),
    "deer": (95, 119, 33),
    "dog": (94, 157, 35),
    "engine": (78, 108, 48),
    "environmental": (78, 135, 27),
    "fireworks": (122, 133, 52),
    "footsteps": (76, 92, 67),
    "frog": (93, 137, 29),
    "gun": (68, 102, 43),
    "hippogriff": (61, 88, 30),
    "katydid": (87, 118, 38),
    "monkey": (44, 57, 25),
    "noise": (88, 115, 70),
    "redsquirrel": (73, 93, 37),
    "siren": (62, 77, 45),
    "squirrel": (101, 126, 38),
    "toad": (89, 114, 59),
    "tools": (62, 97, 40),
    "treecricket": (126, 177, 25),
    "voice": (88, 114, 34),
    "whistle": (87, 111, 39),
    "wolf": (82, 114, 45),
}

# Catchlights in master coordinates. Keep the tiny glints independent of
# halftoning, particularly where the iris and dark fur share an ink plane.
GLINTS = {
    "bee": (74, 118), "chipmunk": (96, 78), "coyote": (102, 100),
    "cricket": (42, 125), "deer": (115, 97), "dog": (99, 80),
    "frog": (134, 63), "gun": (85, 80), "hippogriff": (66, 38),
    "katydid": (32, 132), "monkey": (89, 59), "redsquirrel": (81, 78),
    "squirrel": (82, 86), "toad": (100, 58), "treecricket": (42, 139),
    "voice": (87, 99), "whistle": (81, 85), "wolf": (94, 89),
}


# Center and radius of eyes with a pale lower rim against dark surroundings.
RIMS = {
    "chipmunk": (97, 82, 12), "dog": (100, 82, 8),
    "monkey": (89, 60, 10), "cricket": (42, 129, 10),
}


def _sample(values):
    return np.asarray(Image.fromarray(values.astype(np.float32)).resize(
        (SIZE, SIZE), Image.Resampling.LANCZOS))


def _extreme(tones, method, width):
    return np.asarray(Image.fromarray(tones.astype(np.uint8)).filter(
        method(width)), dtype=np.float32)


def _tones(family, source, u, v):
    """Separate features that share a gray level but differ in color."""
    art = source.filter(ImageFilter.GaussianBlur(.89))
    red, green, blue, _ = np.asarray(art, dtype=np.float32).transpose(2, 0, 1)
    tone = .30 * red + .57 * green + .13 * blue
    # The "gun" sound uses a hunter in a plaid shirt and a green cap.
    if family == "gun":
        shirt = (v > 133) & (red > 2.1 * green)
        tone[shirt] = red[shirt] * .54
        hat = (v < 130) & (green > red * .91)
        tone[hat] *= 1.17
        beard = (v > 106) & (v < 144) & (u < 113) & (tone < 119)
        tone[beard] *= .71
    elif family in {"voice", "whistle"}:
        tone[green > red] = 0
    elif family == "squirrel":
        paws = (u < 128) & (v > 165) & (v < 219) & (tone < 167)
        tone[paws] *= .84
    elif family == "fireworks":
        tone[red < green] = 70

    return tone


def _layers(family, tone, alpha, u, v):
    """Locate solid ink and the shadow planes at master resolution."""
    dark, pale, contrast = LEVELS[family]
    # Emphasize the dark side where contiguous pale planes would merge.
    # Keep true dark details in a separate mask so a thin contour survives
    # resizing even when surrounded by a wide area of blank paper.
    high = _extreme(tone, ImageFilter.MaxFilter, 5)
    edge = high - tone > contrast
    solid = (tone < dark) | edge
    shadow = (tone >= dark) & (tone < pale) & ~edge
    # Cut a fine light accent on the bright side of adjacent dark layers.
    if family in {"hippogriff", "monkey", "voice", "whistle", "tools", "gun"}:
        low = _extreme(tone, ImageFilter.MinFilter, 7)
        bright = (tone < dark) & (tone - low > 14) & (low > 7)
        if family in {"voice", "whistle"}:
            bright &= (u > 104) | (v < 71)
        elif family == "hippogriff":
            bright &= u > 95
        elif family == "gun":
            bright &= v < 67
        bright &= _extreme(alpha, ImageFilter.MinFilter, 7) > 90
        solid[bright] = False
    if family == "bee":
        # Separate the two pale overlapping wings.
        fold = 111 - .86 * (u - 113) + .0035 * (u - 113) ** 2
        solid[(u > 111) & (u < 199) & (abs(v - fold) < 1.36)] = True
    elif family == "dog":
        # Preserve the grizzled edge of the dog's muzzle against its lower lip.
        lip = np.interp(u, [32, 36, 46, 59, 68, 78, 92], [141, 140, 144, 149, 151, 150, 145])
        # One dark contour with a line of air above it survives at panel scale.
        span = (u >= 32) & (u <= 92)
        solid[span & (abs(v - lip - 1) < 1.55)] = True
        highlight = span & (abs(v - lip + 2) < 1.5)
        nose = np.interp(u, [25, 32, 39, 47, 50], [128, 133, 132, 126, 120])
        highlight |= (u >= 25) & (u <= 50) & (abs(v - nose) < 1.4)
        solid[highlight] = shadow[highlight] = False
    inside = alpha > 112
    return solid & inside, shadow & inside


def render(family: str, source: Image.Image) -> Image.Image:
    """Return black-on-white artwork ready for the 104 px e-paper layout."""
    if source.size != (256, 256) or source.mode != "RGBA":
        raise ValueError(f"{family} needs a 256 × 256 RGBA portrait")
    alpha = np.asarray(source.getchannel("A"))
    v, u = np.indices(alpha.shape)
    tone = _tones(family, source, u, v)
    solid, shadow = _layers(family, tone, alpha, u, v)
    black = _sample(solid) >= .4
    y, x = np.mgrid[:SIZE, :SIZE]
    black |= (_sample(shadow) > .48) & ((x + y) % 4 == 0)

    # A four-connected outline avoids thickening slanted edges. The low
    # coverage threshold on insects retains their fine antennae and feet.
    thin = family in {"cricket", "katydid", "treecricket"}
    silhouette = _sample(alpha) > (60 if thin else 112)
    core = silhouette.copy()
    for axis in (0, 1):
        core &= np.roll(silhouette, 1, axis) & np.roll(silhouette, -1, axis)
    black = silhouette & (black | ~core)

    if family in RIMS:
        ex, ey, radius = RIMS[family]
        dx, dy = x + .5 - ex * SIZE / 256, y + .5 - ey * SIZE / 256
        distance = np.hypot(dx, dy)
        black[distance < radius * SIZE / 256 - .7] = True
        line = np.abs(distance - radius * SIZE / 256) < .56
        black[line & ((dy > 1) | (dx > 2))] = False
    if family in GLINTS:
        cx, cy = GLINTS[family]
        px, py = int(cx * SIZE / 256), int(cy * SIZE / 256)
        black[py, px] = False
        if family in {"bee", "chipmunk", "cricket", "deer", "dog", "frog",
                      "monkey", "redsquirrel", "squirrel", "toad"}:
            black[py, px + 1] = black[py + 1, px] = False
    if family == "dog":
        # Far eye, then the two brass rivets in the pale collar plate.
        black[30, 23] = False
        black[74, 69] = black[67, 82] = True
    return Image.fromarray(~black)

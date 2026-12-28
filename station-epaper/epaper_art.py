"""One-bit, black-on-white portraits for the Waveshare panel."""
from base64 import b64decode
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter, ImageOps


ART = Path(__file__).resolve().parent.parent / "bird-emoji"
SIZE = 104


@lru_cache(maxsize=4)
def _screen(size):
    """Ordered ink densities keep flat patches of plumage evenly textured."""
    bayer = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))
    return Image.frombytes("L", (size, size), bytes(
        8 + 16 * bayer[y % 4][x % 4] for y in range(size) for x in range(size)))


def make_portrait(source: Image.Image, size=SIZE) -> Image.Image:
    """Render a transparent color master at the final pixel pitch, ready to paste."""
    art = source.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    silhouette = art.getchannel("A").point(lambda a: 255 if a >= 112 else 0)
    inside = silhouette.filter(ImageFilter.MinFilter(3))

    # A little of the brightest channel separates saturated red and blue
    # feathers from the dark brown outline. Gently stretch the bird's own
    # tonal range so even a crow retains its feather markings.
    rgb = art.convert("RGB")
    red, green, blue = rgb.split()
    peak = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    tones = Image.blend(rgb.convert("L"), peak, .18)
    tones = Image.blend(tones, ImageOps.autocontrast(tones, cutoff=3, mask=inside), .22)
    tones = tones.filter(ImageFilter.UnsharpMask(radius=1.55, percent=110, threshold=4))
    tones = tones.point(lambda v: 255 * (max(0, v - 30) / 204) ** .79)
    paper = ImageChops.subtract(tones, _screen(size)).point(lambda v: 255 if v else 0, "1")
    # A specular highlight in a dark eye might occupy only one output pixel.
    highlights = ImageChops.subtract(tones, tones.filter(ImageFilter.GaussianBlur(2)))
    paper.paste(255, mask=highlights.point(lambda v: 255 if v >= 72 else 0))
    paper.paste(0, mask=ImageChops.subtract(silhouette, inside))
    paper.paste(255, mask=ImageOps.invert(silhouette))
    return paper


# The fallback must remain available even when the external artwork is missing.
_UNKNOWN_PNG = (
    b"iVBORw0KGgoAAAANSUhEUgAAAGgAAABoAQAAAAA1Z4gMAAACzUlEQVR4nG3UMYvcRhQH8P8w4aZZ"
    b"VqjKGZaTQz5AbNys4YgO0qY1pDwIJO2aNA4caI4UboyNOy8O8VeZJYnXhcLV6bTZkEulmyXNHAz6"
    b"Z2dGktchgkX8GGnfmzdPDzy88B+twk2XvcKqgyK9IjpUpKlWpJWEPy5JRVexEYS7KOkLfF7SIMk9"
    b"gSq4skm7plpd8WdXwbmK26e0a65dBe8qvi3ovyZtBVryWcXuwV4EN+QxyTukTrq/15IUUd133D/N"
    b"ThLc0n/boKzps5izfwvImq5Megfgr8pVBG95q/f6JskOiru1dHiv26Tzase+DlFNlD0/lDGHugxS"
    b"Tf+eCAEKI1OtZXjwAojqjoKssmWvjyBM6YqoCUotNZkF+QnOjZIuexp1jK/OptLIda8f706UFtte"
    b"r+7OMoF/Up7Qn7qp0o8HfeZmBaI64Kyys1M8DGr2+dPO7iUJooyak/AFUYyyBQ7WLCAYNQvvaZQH"
    b"6pKQRPuBOkXaSS9/gsrPp4MyAE8GdUHHU8R4SfOsF4OcAr4fJL3SSJX/CVBemlSXsN2iEzZbjwr3"
    b"H6J8VNmJQaTO7L2o2P4NsEh7WJTsFhA2dA93G9JfoPw79tn2mrRX7OokkpvX/P1VjLMmucof5fmo"
    b"523btrFbr/Z9PKnrur7p1d1ZLpdvroNekF2e53mlenHatjdODgo/O+qSbE5HmSNhpqP+PIJRo6zE"
    b"ubwcJfRCbIZcnDBzPB7kz5oZHgT9ylC3xRRyEDFXOuo6fDN6JkzUH2Htlww2Zr0Nf9NIfRq1W/IN"
    b"rTBZ0su8KBysjJVwbdveeMwR5b+s6yviJJ2UD0WhVjpWt7u/LwobaeI58KRtW1r0elbXdTrFoFUo"
    b"JvFJ0ibP849pvkiyISB3WZKf1PVv9EVSPIUwQtKMvAynYIaJaUJAOchN6tpkgzqxXOpqnK0mfiKD"
    b"Yqu9n7u+/N8pfHj9C+Fyfqp8IhsLAAAAAElFTkSuQmCC"
)


@lru_cache(maxsize=1)
def _unknown():
    """Listening bird with two question marks when no portrait is available."""
    with Image.open(BytesIO(b64decode(_UNKNOWN_PNG))) as image:
        return image.copy()


def archive_member(name):
    """The home preview can mount its portraits and fonts as a single file."""
    path = ART / "epaper.zip"
    if not path.is_file():
        return None
    from zipfile import BadZipFile, ZipFile
    try:
        with ZipFile(path) as archive:
            return BytesIO(archive.read(name))
    except (BadZipFile, KeyError, OSError):
        return None


@lru_cache(maxsize=48)
def portrait(code):
    """Prefer the finished one-bit PNG. Only new artwork needs conversion on the Pi."""
    if code and code.isalnum():
        name = f"{code}-{SIZE}.png"
        path = ART / "epaper" / name
        # The home website overlay can be newer than the base container.
        source = archive_member(name) or (path if path.is_file() else None)
        if source is not None:
            try:
                with Image.open(source) as image:
                    if image.mode == "1" and image.size == (SIZE, SIZE):
                        return image.copy()
            except OSError:
                pass
        try:
            with Image.open(ART / "web" / f"{code}-256.png") as image:
                return make_portrait(image)
        except OSError:
            pass
    return _unknown()

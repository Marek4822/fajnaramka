"""Turns any picture into something that looks good on a Spectra 6 panel.

First the user's brightness / contrast / saturation / sharpness are applied, then
the picture is dithered to the six inks in one of these looks:

  clear    the default. Uses the real ink colours (the white is light grey, the green
           is dark), squeezes every colour into the range they can reach, and then
           lets refine.c rearrange the dots until they are as hard to see as
           possible. Middle tones are lifted a bit, as the panel has no backlight.
  inks     "clear", but first the picture is adapted to the panel: photo noise is
           smoothed away and colours close to an ink are pulled onto it. That gives
           more solid areas without dots, at the price of some fine detail.
  exact    "clear" without the lift. Closest to the original, but darker.
  samples  like Waveshare's own samples: pretend the inks are pure colours and use
           ordinary dithering. Bright, but the dots are easy to see.

A picture that is already made of the six pure colours, such as Waveshare's
sample files, is shown dot for dot, apart from the cleaning below.

"clean" turns what is nearly white or nearly black into pure white or black. Those
are inks of their own, so such areas get no coloured dots at all.

Every heavy step runs in C (Pillow's or ours), which keeps it fast on a Pi Zero 2 W.
"""
import math
from functools import lru_cache

from PIL import Image, ImageChops, ImageEnhance, ImageFilter, ImageOps

from .refine import available, refine

# (name, code the panel expects, ideal colour, approximate real ink colour).
# If the preview on the website does not match your panel, tune the last column.
INKS = (
    ("black", 0x0, (0, 0, 0), (25, 30, 33)),
    ("white", 0x1, (255, 255, 255), (232, 232, 232)),
    ("yellow", 0x2, (255, 255, 0), (239, 222, 68)),
    ("red", 0x3, (255, 0, 0), (178, 19, 24)),
    ("blue", 0x5, (0, 0, 255), (33, 87, 186)),
    ("green", 0x6, (0, 255, 0), (18, 95, 32)),
)
IDEAL = [ink[2] for ink in INKS]
REAL = [ink[3] for ink in INKS]

# Neutral values for the tuning sliders.
LOOKS = ("clear", "inks", "exact", "samples")
LIFT = 0.85      # gamma of the "clear" look; lower is brighter
NEUTRAL = {"look": "clear", "brightness": 1.0, "contrast": 1.0, "saturation": 1.0, "sharpness": 0.0, "clean": 0.0}

LUT_SIZE = 17
MAX_PIXELS = 50_000_000     # a Pi Zero has 512 MB of memory
# Exponent of the space we dither in. 1.0 = as stored in the file (too bright),
# 2.2 = fully linear (8 bits are too coarse for shadows). 1.8 is close to linear.
DITHER_GAMMA = 1.8


def _to_dither_space(value):
    return 255 * (min(max(value, 0), 255) / 255) ** DITHER_GAMMA


# --- gamut mapping ----------------------------------------------------------
# The six inks span a polyhedron in colour space. Colours outside of it cannot be
# mixed; left alone, the dither piles up error and smears. We move each one to the
# closest reachable colour, measured so that lightness matters more than hue.

def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _mix(origin, *terms):
    x, y, z = origin
    for vec, amount in terms:
        x, y, z = x + vec[0] * amount, y + vec[1] * amount, z + vec[2] * amount
    return (x, y, z)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


LIGHTNESS_WEIGHT = 1.5


def _to_opponent(rgb):
    r, g, b = rgb
    y = 0.299 * r + 0.587 * g + 0.114 * b
    return (y * LIGHTNESS_WEIGHT, (b - y) * 0.564, (r - y) * 0.713)


def _from_opponent(p):
    y = p[0] / LIGHTNESS_WEIGHT
    b, r = p[1] / 0.564 + y, p[2] / 0.713 + y
    return (r, (y - 0.299 * r - 0.114 * b) / 0.587, b)


def _hull_faces(points):
    """Outward-facing triangles of the convex hull, by brute force (6 points)."""
    faces = []
    n = len(points)
    for i in range(n):
        for j in range(i + 1, n):
            for k in range(j + 1, n):
                a, b, c = points[i], points[j], points[k]
                normal = _cross(_sub(b, a), _sub(c, a))
                sides = [_dot(normal, _sub(points[m], a)) for m in range(n) if m not in (i, j, k)]
                if all(s <= 0 for s in sides):
                    faces.append((a, b, c, normal))
                elif all(s >= 0 for s in sides):
                    faces.append((a, c, b, _mix((0, 0, 0), (normal, -1))))
    return faces


def _closest_on_triangle(p, a, b, c):
    """Ericson, Real-Time Collision Detection, section 5.1.5."""
    ab, ac, ap = _sub(b, a), _sub(c, a), _sub(p, a)
    d1, d2 = _dot(ab, ap), _dot(ac, ap)
    if d1 <= 0 and d2 <= 0:
        return a
    bp = _sub(p, b)
    d3, d4 = _dot(ab, bp), _dot(ac, bp)
    if d3 >= 0 and d4 <= d3:
        return b
    vc = d1 * d4 - d3 * d2
    if vc <= 0 <= d1 and d3 <= 0:
        return _mix(a, (ab, d1 / (d1 - d3)))
    cp = _sub(p, c)
    d5, d6 = _dot(ab, cp), _dot(ac, cp)
    if d6 >= 0 and d5 <= d6:
        return c
    vb = d5 * d2 - d1 * d6
    if vb <= 0 <= d2 and d6 <= 0:
        return _mix(a, (ac, d2 / (d2 - d6)))
    va = d3 * d6 - d5 * d4
    if va <= 0 and d4 >= d3 and d5 >= d6:
        return _mix(b, (_sub(c, b), (d4 - d3) / ((d4 - d3) + (d5 - d6))))
    denom = va + vb + vc
    return _mix(a, (ab, vb / denom), (ac, vc / denom))


@lru_cache(maxsize=1)
def _gamut_lut():
    black, white = REAL[0], REAL[1]
    faces = _hull_faces([_to_opponent(c) for c in REAL])
    last = LUT_SIZE - 1

    def reachable(r, g, b):
        # Stretch file black..white onto ink black..white first.
        rgb = [black[i] + (white[i] - black[i]) * v / last for i, v in enumerate((r, g, b))]
        p = _to_opponent(rgb)
        if all(_dot(n, _sub(p, a)) <= 1e-6 for a, _, _, n in faces):
            return rgb
        best = min((_closest_on_triangle(p, a, b_, c) for a, b_, c, _ in faces),
                   key=lambda q: _dot(_sub(p, q), _sub(p, q)))
        return _from_opponent(best)

    return ImageFilter.Color3DLUT.generate(
        LUT_SIZE, lambda r, g, b: tuple(min(max(v / 255, 0), 1) for v in
                                        reachable(r * last, g * last, b * last)))


@lru_cache(maxsize=1)
def _pull_lut():
    """Moves colours towards their nearest ink, the closer the stronger."""
    inks = [_to_opponent(colour) for colour in REAL]
    all_the_way, not_at_all = 0.3, 0.85     # distance to nearest ink / to second nearest

    def pull(*rgb):
        colour = [v * 255 for v in rgb]
        here = _to_opponent(colour)
        (near, ink), (second, _) = sorted((math.dist(here, p), i) for i, p in enumerate(inks))[:2]
        x = min(max((not_at_all - near / second) / (not_at_all - all_the_way), 0), 1)
        amount = x * x * (3 - 2 * x)        # eases in and out, so no visible borders
        return tuple(min(max((v + (goal - v) * amount) / 255, 0), 1) for v, goal in zip(colour, REAL[ink]))

    return ImageFilter.Color3DLUT.generate(25, pull)


# --- palettes ---------------------------------------------------------------

def _palette_image(colours):
    flat = [round(v) for colour in colours for v in colour]
    flat += flat[:3] * (256 - len(colours))   # unused slots repeat black
    image = Image.new("P", (1, 1))
    image.putpalette(flat)
    return image


# Slots 6..255 are copies of black, fold them back onto slot 0.
_FOLD = bytes(i if i < len(INKS) else 0 for i in range(256))


def _quantize(rgb, colours, dither):
    indexed = rgb.quantize(palette=_palette_image(colours), dither=dither)
    return _indexed(indexed.size, indexed.tobytes().translate(_FOLD))


def _indexed(size, data):
    """An image of ink numbers that *displays* with the real ink colours."""
    image = Image.frombytes("P", size, data)
    image.putpalette([v for colour in REAL for v in colour] + list(REAL[0]) * (256 - len(REAL)))
    return image


# --- public API -------------------------------------------------------------

def warm_up():
    """Build the lookup table ahead of time and compile refine.c (takes some seconds on a Pi)."""
    _gamut_lut()
    _pull_lut()
    available()


def is_ready_made(image):
    """True if the picture already consists of nothing but the six pure colours."""
    colours = image.convert("RGB").getcolors(len(IDEAL))
    return colours is not None and all(colour in IDEAL for _, colour in colours)


def clean_extremes(image, near_white, near_black, blur, fade):
    """Nearly white -> white and nearly black -> black.

    The limits are distances (0-255) for the most different colour channel, judged
    on a blurred copy. fade: blend in up to twice the limit, or cut off sharply.
    """
    red, green, blue = image.filter(ImageFilter.GaussianBlur(blur)).split()
    lowest = ImageChops.darker(ImageChops.darker(red, green), blue)
    highest = ImageChops.lighter(ImageChops.lighter(red, green), blue)

    def strength(distance, limit):
        if distance <= limit:
            return 255
        return max(0, round(255 * (2 - distance / limit))) if fade and limit else 0

    to_white = lowest.point([strength(255 - v, near_white) for v in range(256)])
    to_black = highest.point([strength(v, near_black) for v in range(256)])
    image = Image.composite(Image.new("RGB", image.size, "white"), image, to_white)
    return Image.composite(Image.new("RGB", image.size, "black"), image, to_black)


def compare_looks(image, tuning):
    """The middle of the picture once in every look, left to right."""
    width, height = image.size
    canvas = _indexed(image.size, bytes([1]) * (width * height))
    strip = (width - 4 * (len(LOOKS) - 1)) // len(LOOKS)
    middle = image.crop(((width - strip) // 2, 0, (width - strip) // 2 + strip, height))
    for i, look in enumerate(LOOKS):
        canvas.paste(convert(middle, tuning={**tuning, "look": look}), (i * (strip + 4), 0))
    return canvas


def convert(image, mode="photo", tuning=None):
    """RGB picture -> "P" image whose pixels are indexes into INKS.

    mode "photo" dithers. mode "graphic" snaps to the nearest pure ink instead,
    which keeps text and flat shapes perfectly sharp.
    """
    image = image.convert("RGB")
    t = {**NEUTRAL, **(tuning or {})}
    if mode == "graphic":
        return _quantize(image, IDEAL, Image.Dither.NONE)
    if is_ready_made(image):
        if t["clean"]:      # wider blur: here a "colour" is the average of many dots
            image = clean_extremes(image, 50 * t["clean"], 50 * t["clean"], blur=2.5, fade=False)
        return _quantize(image, IDEAL, Image.Dither.NONE)

    if t["look"] == "inks":
        for _ in range(2):      # removes grain but keeps edges
            image = image.filter(ImageFilter.MedianFilter(3))
        t["contrast"] *= 1.05
        t["saturation"] *= 1.12
    for enhancer, amount in ((ImageEnhance.Brightness, t["brightness"]),
                             (ImageEnhance.Contrast, t["contrast"]),
                             (ImageEnhance.Color, t["saturation"])):
        if amount != 1:
            image = enhancer(image).enhance(amount)
    if t["sharpness"]:
        image = image.filter(ImageFilter.UnsharpMask(radius=1.2, percent=int(t["sharpness"] * 100), threshold=2))

    if t["clean"]:
        image = clean_extremes(image, 25 * t["clean"], 28 * t["clean"], blur=1, fade=True)
    if t["look"] == "samples":
        return _quantize(image, IDEAL, Image.Dither.FLOYDSTEINBERG)
    if t["look"] in ("clear", "inks"):
        image = image.point([round(255 * (v / 255) ** LIFT) for v in range(256)] * 3)
    target = image.filter(_gamut_lut())
    if t["look"] == "inks":
        target = target.filter(_pull_lut())
    image = target.point([round(_to_dither_space(v)) for v in range(256)] * 3)
    inks = [tuple(_to_dither_space(v) for v in colour) for colour in REAL]
    first = _quantize(image, inks, Image.Dither.FLOYDSTEINBERG)
    return _indexed(first.size, refine(target.tobytes(), first.tobytes(), first.size, REAL))


_HIGH = bytes((INKS[i][1] if i < len(INKS) else 0) << 4 for i in range(256))
_LOW = bytes(INKS[i][1] if i < len(INKS) else 0 for i in range(256))


def pack(indexed):
    """Two pixels per byte, the format the panel's memory uses."""
    data = indexed.tobytes()
    high, low = data[0::2].translate(_HIGH), data[1::2].translate(_LOW)
    joined = int.from_bytes(high, "big") | int.from_bytes(low, "big")
    return joined.to_bytes(len(high), "big")


def in_pure_colours(indexed):
    """An RGB image that comes out of convert(..., "graphic") exactly the same."""
    image = indexed.copy()
    image.putpalette([v for colour in IDEAL for v in colour] + list(IDEAL[0]) * (256 - len(IDEAL)))
    return image.convert("RGB")


def seen_from_afar(indexed, blur=1.0):
    """The picture with its dots blended in linear light, the way the eye does it.

    For the website: a browser that shrinks the raw dots shows false grain.
    """
    linear = indexed.convert("RGB").point([round(_to_dither_space(v)) for v in range(256)] * 3)
    linear = linear.filter(ImageFilter.GaussianBlur(blur))
    return linear.point([round(255 * (v / 255) ** (1 / DITHER_GAMMA)) for v in range(256)] * 3)


def open_upload(file, max_side):
    """Reads any picture file. Returns (RGB image, whether it is ready-made for e-ink)."""
    try:
        with Image.open(file) as image:
            if image.width * image.height > MAX_PIXELS:
                raise ValueError("That picture has too many pixels (50 megapixels at most).")
            # Already prepared for e-ink? Then keep every single dot.
            exact = max(image.size) <= max_side and image.format != "JPEG" and is_ready_made(image)
            image.draft("RGB", (max_side, max_side))    # decodes big JPEGs at reduced size
            image.thumbnail((max_side * 2, max_side * 2), Image.Resampling.BOX)
            picture = ImageOps.exif_transpose(image)
            if picture.mode != "RGB":                   # transparent parts become white
                picture = picture.convert("RGBA")
                white = Image.new("RGBA", picture.size, "white")
                picture = Image.alpha_composite(white, picture).convert("RGB")
    except ValueError:
        raise
    except Exception:
        raise ValueError("This file is not a picture I can read. Try JPG or PNG.")
    picture.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    return picture, exact


def fit(image, size, how="fill"):
    """Resize to exactly `size`. how: fill (crop), blur, white or black (letterbox)."""
    image = image.convert("RGB")
    if how == "fill":
        return ImageOps.fit(image, size, Image.Resampling.LANCZOS, centering=(0.5, 0.45))
    inner = ImageOps.contain(image, size, Image.Resampling.LANCZOS)
    if how == "blur":
        small = ImageOps.fit(image, (size[0] // 8, size[1] // 8), Image.Resampling.BILINEAR)
        small = small.filter(ImageFilter.GaussianBlur(4))
        canvas = small.resize(size, Image.Resampling.BICUBIC)
    else:
        canvas = Image.new("RGB", size, how)
    canvas.paste(inner, ((size[0] - inner.width) // 2, (size[1] - inner.height) // 2))
    return canvas


def crop(image, size, x, y, zoom):
    """The part around x, y (0-1) as an image of `size`. Zoom 1 shows as much as possible."""
    image = image.convert("RGB")
    scale = max(size[0] / image.width, size[1] / image.height) * zoom
    width, height = min(size[0] / scale, image.width), min(size[1] / scale, image.height)
    left = min(max(x * image.width - width / 2, 0), image.width - width)
    top = min(max(y * image.height - height / 2, 0), image.height - height)
    return image.resize(size, Image.Resampling.LANCZOS, box=(left, top, left + width, top + height))


def colour_bars(size):
    """Test card: one bar per ink, using ideal colours (render as "graphic")."""
    image = Image.new("RGB", size, "white")
    for i, colour in enumerate(IDEAL):
        x0, x1 = size[0] * i // len(IDEAL), size[0] * (i + 1) // len(IDEAL)
        image.paste(colour, (x0, 0, x1, size[1]))
    return image

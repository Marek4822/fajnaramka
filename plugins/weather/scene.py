"""A small landscape that follows the weather. Solid inks only, so no dots.

The sun and moon travel across the sky, trees lean and smoke drifts with the
wind, snow covers the ground when it is cold, and windows light up in the dark.
"""
import math
import random

from .icons import BLACK, BLUE, KINDS, WHITE, YELLOW

RED, GREEN = (255, 0, 0), (0, 255, 0)
HEAVY = {1006: 1, 1009: 2, 1117: 2, 1186: 1, 1189: 1, 1192: 2, 1195: 2, 1201: 2, 1207: 2, 1219: 1, 1222: 2, 1225: 2,
         1243: 2, 1246: 2, 1252: 2, 1258: 2, 1264: 2, 1276: 2, 1282: 2}


def draw_scene(draw, box, code, light, progress, wind, cold):
    """box: x0, y0, x1, y1. light: "day", "dusk" or "night". wind: km/h.
    progress: how far the sun (or the moon) is on its way, 0-1. cold: below zero."""
    x0, y0, x1, y1 = box
    width, height = x1 - x0, y1 - y0
    kind, heavy = KINDS.get(code, "cloud"), HEAVY.get(code, 0)
    clear = kind in ("sun", "partly")
    lean = min(wind, 60) / 60
    rng = random.Random(code)       # same weather, same picture: no needless refresh
    white_ground = kind == "snow" or (cold and kind == "sleet")
    horizon = y1 - height * 0.22
    upright = height > width * 0.6      # portrait: keep the sky things further right

    dark = light == "night" or kind == "thunder"
    sky = BLACK if dark else RED if light == "dusk" and clear else BLUE
    draw.rectangle((x0, y0, x1 - 1, y1 - 1), fill=sky)

    # Sun, moon and stars
    track = (x0 + width * (0.72 + 0.18 * progress if upright else 0.53 + 0.4 * progress), horizon - 25 - math.sin(math.pi * progress) * height * 0.42)
    if light == "night":
        if clear:
            for _ in range(38):
                x, y, r = rng.uniform(x0, x1), rng.uniform(y0, horizon - 20), rng.choice((1, 1, 1, 2))
                draw.ellipse((x - r, y - r, x + r, y + r), fill=rng.choice((WHITE, WHITE, YELLOW)))
            _moon(draw, *track, 34, sky)
    elif kind in ("sun", "partly", "fog"):
        _sun(draw, *track, 38, rays=kind != "fog", sky=sky)
    if light == "dusk" and clear:
        for i, colour in enumerate((YELLOW, RED, YELLOW)):      # glow above the hills
            y = horizon - 11 + i * 9
            draw.rectangle((x0, y, x1 - 1, y + (5 if i < 2 else 60)), fill=colour)

    # Clouds, away from the words on the left
    spots = {"sun": [], "partly": [(0.66, 0.42, 0.75), (0.93, 0.24, 0.55)],
             "fog": [(0.85, 0.2, 0.8)]}.get(kind, [(0.63, 0.17, 0.8), (0.9, 0.14, 1), (0.77, 0.29, 1.1)])
    if kind == "cloud" and heavy:
        spots = [(0.56, 0.4, 0.7)] + spots
    for cx, cy, size in spots:
        if upright:
            cx = 0.72 + (cx - 0.6) * 0.7
        _cloud(draw, x0 + width * cx, y0 + height * cy, 62 * size)
    if kind in ("rain", "sleet", "snow", "thunder"):
        _falling(draw, rng, (x0 + width * 0.5, y0 + height * 0.36, x1, horizon + 20), kind, 26 + 22 * heavy, lean)
    if kind == "thunder":
        for cx, size in ((0.68, 1), (0.88, 1.35)):
            x, y = x0 + width * cx, y0 + height * 0.36
            bolt = [(8, 0), (-12, 34), (2, 34), (-8, 66), (18, 24), (4, 24), (14, 0)]
            draw.polygon([(x + px * size, y + py * size) for px, py in bolt], fill=YELLOW, outline=BLACK)

    # Hills
    back = WHITE if white_ground else BLUE if dark else GREEN
    front = WHITE if white_ground else GREEN
    line = WHITE if dark and not white_ground else BLACK
    _hill(draw, box, horizon, height * 0.05, 0.9, 3.3, back, line)
    for px, size in ((0.5, 0.55), (0.9, 0.6), (0.96, 0.75)):
        x = x0 + width * px
        _tree(draw, x, _hill_y(box, horizon, height * 0.05, 0.9, 3.3, x) + 6, 62 * size, lean, white_ground)
    low, wave = horizon + height * 0.1, height * 0.03
    _hill(draw, box, low, wave, 0.9, 2.6, front, BLACK)

    # House and garden
    hx = x0 + width * 0.74
    hy = _hill_y(box, low, wave, 0.9, 2.6, hx) + 18
    if cold or white_ground:
        _smoke(draw, hx + 25, hy - 88, lean, WHITE if sky != WHITE else BLACK)
    _house(draw, hx, hy, light != "day" or kind == "thunder", white_ground)
    for px, size in ((0.60, 1), (0.655, 0.75), (0.86, 1.05)):
        x = x0 + width * px
        _tree(draw, x, _hill_y(box, low, wave, 0.9, 2.6, x) + 14, 78 * size, lean, white_ground)
    if kind == "fog":
        for i in range(5):
            y, shift = horizon - 42 + i * 17, (i % 2) * 40
            draw.rounded_rectangle((x0 + width * 0.48 + shift, y, x1 - 50 + shift, y + 7), 3, fill=WHITE)


def _hill_y(box, level, wave, bends, phase, x):
    return level - wave * math.sin((x - box[0]) / (box[2] - box[0]) * math.tau * bends + phase)


def _hill(draw, box, level, wave, bends, phase, fill, line):
    x0, _, x1, y1 = box
    top = [(x, _hill_y(box, level, wave, bends, phase, x)) for x in range(int(x0), int(x1) + 8, 8)]
    draw.polygon(top + [(x1 + 8, y1 - 1), (x0, y1 - 1)], fill=fill)
    draw.line(top, fill=line, width=3)


def _sun(draw, x, y, r, rays, sky):
    if rays:
        for i in range(12):
            a = math.tau * i / 12
            reach = 1.75 if i % 2 else 1.55
            draw.line([(x + math.cos(a) * r * d, y + math.sin(a) * r * d) for d in (1.25, reach)], fill=YELLOW, width=6)
    draw.ellipse((x - r, y - r, x + r, y + r), fill=YELLOW, outline=BLACK if sky != RED else None, width=3)


def _moon(draw, x, y, r, sky):
    draw.ellipse((x - r, y - r, x + r, y + r), fill=YELLOW)
    draw.ellipse((x - r * 0.35, y - r * 1.2, x + r * 1.45, y + r * 0.6), fill=sky)


def _cloud(draw, x, y, s):
    puffs = ((-0.75, 0.12, 0.42), (-0.2, -0.2, 0.55), (0.42, -0.05, 0.46), (0.85, 0.2, 0.33))
    for grow, colour in ((0, BLACK), (3, WHITE)):       # black shape, smaller white one on top
        for px, py, r in puffs:
            r = r * s - grow
            draw.ellipse((x + px * s - r, y + py * s - r, x + px * s + r, y + py * s + r), fill=colour)
        draw.rounded_rectangle((x - 1.1 * s + grow, y + grow, x + 1.15 * s - grow, y + 0.54 * s - grow), 0.25 * s, fill=colour)


def _falling(draw, rng, area, kind, count, lean):
    x0, y0, x1, y1 = area
    columns = 12
    for i in range(count):      # spread evenly, then nudged, so there are no clumps
        x = x0 + (x1 - x0) * ((i % columns) + rng.random()) / columns
        y = y0 + (y1 - y0) * ((i // columns) + rng.random()) / math.ceil(count / columns)
        if kind == "snow" or (kind == "sleet" and i % 2):
            r = rng.choice((2, 3, 4))
            draw.ellipse((x - r, y - r, x + r, y + r), fill=WHITE)
        else:
            draw.line((x, y, x + 2 + 16 * lean, y + 17), fill=WHITE, width=3)


def _tree(draw, x, y, s, lean, snowy):
    draw.rectangle((x - s * 0.06, y - s * 0.2, x + s * 0.06, y), fill=BLACK)
    for i, (half, bottom, top) in enumerate(((0.34, 0.16, 0.6), (0.27, 0.42, 0.82), (0.19, 0.66, 1.05))):
        push = s * 0.22 * lean
        points = [(x - half * s + push * bottom, y - bottom * s), (x + half * s + push * bottom, y - bottom * s),
                  (x + push * top * 1.6, y - top * s)]
        draw.polygon(points, fill=GREEN)
        draw.line(points + points[:2], fill=BLACK, width=2)
        if snowy:
            tip = points[2]
            cap = [tip] + [(tip[0] + (p[0] - tip[0]) * 0.5, tip[1] + (p[1] - tip[1]) * 0.5) for p in points[:2]]
            draw.polygon(cap, fill=WHITE, outline=BLACK)


def _house(draw, x, y, lit, snowy):
    draw.rectangle((x + 18, y - 82, x + 31, y - 55), fill=RED, outline=BLACK, width=2)      # chimney
    draw.rectangle((x - 38, y - 44, x + 38, y), fill=WHITE, outline=BLACK, width=3)
    roof = [(x - 50, y - 42), (x, y - 84), (x + 50, y - 42)]
    draw.polygon(roof, fill=WHITE if snowy else RED)
    draw.line(roof + roof[:2], fill=BLACK, width=3)
    for wx in (-28, 8):
        draw.rectangle((x + wx, y - 33, x + wx + 20, y - 15), fill=YELLOW if lit else BLUE, outline=BLACK, width=2)
        draw.line((x + wx + 10, y - 33, x + wx + 10, y - 15), fill=BLACK, width=2)
    draw.rectangle((x - 6, y - 25, x + 6, y), fill=RED, outline=BLACK, width=2)


def _smoke(draw, x, y, lean, colour):
    for i in range(4):
        r = 5 + i * 2.5
        cx, cy = x + i * (5 + 22 * lean), y - i * (15 - 9 * lean)
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=colour, outline=BLACK, width=2)

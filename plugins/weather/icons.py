"""Weather symbols in the panel's own inks, for a white background."""
import math

YELLOW, BLUE, WHITE, BLACK = (255, 255, 0), (0, 0, 255), (255, 255, 255), (0, 0, 0)

# https://www.weatherapi.com/docs/weather_conditions.json
_CODES = {
    "sun": [1000],
    "partly": [1003],
    "cloud": [1006, 1009],
    "fog": [1012, 1015, 1018, 1021, 1024, 1027, 1030, 1033, 1036, 1039, 1042, 1045, 1048, 1135, 1147],
    "rain": [1063, 1150, 1153, 1168, 1171, 1180, 1183, 1186, 1189, 1192, 1195, 1198, 1201, 1240, 1243, 1246],
    "snow": [1066, 1114, 1117, 1210, 1213, 1216, 1219, 1222, 1225, 1255, 1258],
    "sleet": [1069, 1072, 1204, 1207, 1237, 1249, 1252, 1261, 1264],
    "thunder": [1087, 1273, 1276, 1279, 1282],
}
KINDS = {code: kind for kind, codes in _CODES.items() for code in codes}


def draw_icon(draw, code, cx, cy, size, night=False):
    """Draws into a square of `size` around cx, cy."""
    kind = KINDS.get(code, "cloud")
    u = size / 100
    x, y = cx - size / 2, cy - size / 2
    line = max(2, round(6 * u))
    edge = 2 / u        # outlines are always 2 pixels

    def at(*points):
        return [(x + px * u, y + py * u) for px, py in points]

    def sun(sx, sy, r):
        if night:
            draw.polygon(at(*_crescent(sx, sy, r * 1.25)), fill=YELLOW, outline=BLACK, width=2)
            return
        draw.ellipse(at((sx - r, sy - r), (sx + r, sy + r)), fill=YELLOW, outline=BLACK, width=2)
        for i in range(8):
            a = math.pi * i / 4
            draw.line(at(*[(sx + math.cos(a) * d, sy + math.sin(a) * d) for d in (r * 1.4, r * 1.8)]), fill=BLACK, width=2)

    def cloud(top):
        def shape(grow, colour):
            for px, py, r in ((27, 34, 17), (50, 24, 24), (74, 33, 18)):
                r += grow
                draw.ellipse(at((px - r, top + py - r), (px + r, top + py + r)), fill=colour)
            draw.rectangle(at((27, top + 26 - grow), (74, top + 51 + grow)), fill=colour)
        shape(edge / 2, BLACK)
        shape(-edge / 2, WHITE)

    if kind == "sun":
        sun(50, 50, 25)
    elif kind == "partly":
        sun(*((58, 27, 19) if night else (66, 34, 19)))
        cloud(38)
    elif kind == "cloud":
        cloud(24)
    elif kind == "fog":
        cloud(6)
        for i, (left, right) in enumerate(((14, 80), (24, 90))):
            draw.line(at((left, 71 + 15 * i), (right, 71 + 15 * i)), fill=BLACK, width=line)
    else:
        cloud(4)
        for i, px in enumerate((28, 51, 74)):
            if kind == "snow" or (kind == "sleet" and i == 1):
                py, r = 72 + 14 * (i % 2), 6
                draw.ellipse(at((px - r, py - r), (px + r, py + r)), fill=BLUE)
            elif not (kind == "thunder" and i == 1):
                draw.line(at((px + 4, 66), (px - 5, 89)), fill=BLUE, width=line)
        if kind == "thunder":
            draw.polygon(at((54, 46), (36, 74), (49, 74), (42, 99), (66, 67), (53, 67), (62, 46)), fill=YELLOW, outline=BLACK)


def _crescent(cx, cy, r):
    """Outline of a moon: a circle minus a second one up and to the right."""
    bx, by, br = cx + r * 0.5, cy - r * 0.35, r * 0.85
    towards = math.atan2(by - cy, bx - cx)
    outer, inner = [], []
    for i in range(121):
        a = towards + math.tau * i / 120
        px, py = cx + math.cos(a) * r, cy + math.sin(a) * r
        if math.hypot(px - bx, py - by) >= br:
            outer.append((px, py))
        px, py = bx + math.cos(a) * br, by + math.sin(a) * br
        if math.hypot(px - cx, py - cy) <= r:
            inner.append((px, py))
    return outer + inner[::-1]

"""Weather symbols drawn with the panel's own inks, so they have no dots."""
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


def draw_icon(draw, code, x, y, size, background, night=False):
    """Draws into the square of `size` whose top left corner is x, y."""
    kind = KINDS.get(code, "cloud")
    u = size / 100
    line = max(2, round(3 * u))
    dark = background != WHITE
    drop = WHITE if dark else BLUE

    def at(*points):
        return [(x + px * u, y + py * u) for px, py in points]

    def sun(cx, cy, r):
        if night:
            draw.ellipse(at((cx - r, cy - r), (cx + r, cy + r)), fill=YELLOW, outline=None if dark else BLACK, width=line)
            draw.ellipse(at((cx - r * .35, cy - r * 1.2), (cx + r * 1.45, cy + r * .6)), fill=background)
            return
        for i in range(8):
            a = math.pi * i / 4
            points = at(*[(cx + math.cos(a) * d, cy + math.sin(a) * d) for d in (r * 1.3, r * 1.75)])
            draw.line(points, fill=YELLOW if dark else BLACK, width=line * 2 if dark else line)
        draw.ellipse(at((cx - r, cy - r), (cx + r, cy + r)), fill=YELLOW, outline=BLACK, width=line)

    def cloud(top):
        for grow, colour in ((0, BLACK), (line / u, WHITE)):    # black shape, smaller white one on top
            for cx, cy, r in ((28, 32, 18), (50, 22, 22), (72, 32, 18)):
                r -= grow
                draw.ellipse(at((cx - r, top + cy - r), (cx + r, top + cy + r)), fill=colour)
            draw.rectangle(at((28, top + 25 + grow), (72, top + 50 - grow)), fill=colour)

    if kind == "sun":
        sun(50, 50, 26)
    elif kind == "partly":
        sun(66, 32, 18)
        cloud(38)
    elif kind == "cloud":
        cloud(25)
    elif kind == "fog":
        cloud(8)
        for i, (left, right) in enumerate(((14, 78), (24, 88), (14, 70))):
            draw.line(at((left, 68 + 11 * i), (right, 68 + 11 * i)), fill=WHITE if dark else BLACK, width=line * 2)
    else:
        cloud(8)
        for i, px in enumerate((28, 50, 72)):
            if kind == "snow" or (kind == "sleet" and i == 1):
                for a in (0, math.pi / 3, 2 * math.pi / 3):
                    dx, dy = math.cos(a) * 8, math.sin(a) * 8
                    draw.line(at((px - dx, 78 + dy), (px + dx, 78 - dy)), fill=drop, width=line)
            elif not (kind == "thunder" and i == 1):
                draw.line(at((px + 4, 67), (px - 4, 88)), fill=drop, width=line * 2)
        if kind == "thunder":
            draw.polygon(at((52, 54), (38, 78), (49, 78), (44, 99), (64, 70), (53, 70), (60, 54)), fill=YELLOW, outline=BLACK)

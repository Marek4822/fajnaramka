"""Shared look for drawn plugins: black on white, the Inter font, rounded cards.

Only pure ink colours are used, so nothing gets dotted.
"""
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BLACK, WHITE = (0, 0, 0), (255, 255, 255)
YELLOW, RED, BLUE, GREEN = (255, 255, 0), (255, 0, 0), (0, 0, 255), (0, 255, 0)
THIN, NORMAL, BOLD = 250, 500, 650
INTER = str(Path(__file__).with_name("fonts") / "Inter.ttf")
ITALIC = str(Path(__file__).with_name("fonts") / "Inter-Italic.ttf")

DAYS = {"en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
        "pl": ["poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela"]}
MONTHS = {"en": ["January", "February", "March", "April", "May", "June", "July", "August", "September",
                 "October", "November", "December"],
          "pl": ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "września",
                 "października", "listopada", "grudnia"]}


def day_and_month(date, language):
    return f"{date.day} {MONTHS[language][date.month - 1]}"


@lru_cache(maxsize=96)
def font(size, weight=NORMAL, italic=False):
    face = ImageFont.truetype(ITALIC if italic else INTER, size)
    face.set_variation_by_axes([min(max(size, 14), 32), weight])
    return face


def canvas(size):
    """(white image, something to draw on it with)"""
    image = Image.new("RGB", size, WHITE)
    draw = ImageDraw.Draw(image)
    draw.fontmode = "1"     # no in-between colours: the panel has only six inks
    return image, draw


def text(draw, position, words, size, width, anchor="lm", weight=NORMAL, colour=BLACK):
    """One line, made smaller until it fits. Returns the size used."""
    while size > 9 and draw.textlength(words, font(size, weight)) > width:
        size -= 1
    draw.text(position, words, colour, font(size, weight), anchor=anchor)
    return size


def wrap(draw, words, face, width):
    lines = [""]
    for word in words.split():
        longer = f"{lines[-1]} {word}".strip()
        if lines[-1] and draw.textlength(longer, face) > width:
            lines.append(word)
        else:
            lines[-1] = longer
    return lines


def paragraph(draw, box, words, largest, smallest=14, weight=NORMAL, colour=BLACK):
    """Text in a box, as large as fits; what is still too long ends in "…"."""
    x0, y0, x1, y1 = box
    for size in range(largest, smallest - 1, -1):
        face, height = font(size, weight), round(size * 1.35)
        lines = wrap(draw, words, face, x1 - x0)
        room = max(int((y1 - y0) // height), 1)
        if len(lines) <= room and all(draw.textlength(line, face) <= x1 - x0 for line in lines):
            break
    else:
        if len(lines) > room:
            lines = lines[:room]
            while lines[-1] and draw.textlength(lines[-1] + "…", face) > x1 - x0:
                lines[-1] = lines[-1][:-1]
            lines[-1] = lines[-1].rstrip(" ,.;") + "…"
    for i, line in enumerate(lines):
        draw.text((x0, y0 + height * i + height / 2), line, colour, face, anchor="lm")


def card(draw, box, title=""):
    draw.rounded_rectangle(box, 18, outline=BLACK, width=2)
    if title:
        text(draw, (box[0] + 13, box[1] + 18), title, 13, box[2] - box[0] - 22, "lm", BOLD, BLUE)
    return box

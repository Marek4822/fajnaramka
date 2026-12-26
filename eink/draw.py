"""Shared look for drawn plugins: bold black on white, small blue labels, cards with round corners.

Only pure ink colours are used, so nothing gets dotted.
"""
import math
import re
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BLACK, WHITE = (0, 0, 0), (255, 255, 255)
YELLOW, RED, BLUE, GREEN = (255, 255, 0), (255, 0, 0), (0, 0, 255), (0, 255, 0)
THIN, NORMAL, BOLD = 250, 500, 650
INTER = str(Path(__file__).with_name("fonts") / "Inter.ttf")
ITALIC = str(Path(__file__).with_name("fonts") / "Inter-Italic.ttf")
EMOJI_FONT = str(Path(INTER).with_name("NotoEmoji.ttf"))
EMOJI = re.compile("([\U0001F000-\U0001FAFF\u2600-\u2712\u2714-\u27BF\u2B00-\u2BFF\u231A\u231B\u23E9-\u23FA\u2934\u2935\u203C\u2049])")
# Skin colours and the invisible joiners between emoji.
INVISIBLE = re.compile("[\uFE0E\uFE0F\u200D\u20E3\U0001F3FB-\U0001F3FF]")
# This font marks the colour of a heart with stripes. A solid one looks better in one ink.
HEARTS = re.compile("[\u2764\U0001F499-\U0001F49C\U0001F5A4\U0001F90D\U0001F90E\U0001F9E1\U0001FA75-\U0001FA77]")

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


@lru_cache(maxsize=32)
def emoji_font(size):
    font = ImageFont.truetype(EMOJI_FONT, size)
    font.set_variation_by_axes([600])
    return font


def readable(words):
    """What someone typed, without characters that cannot be drawn."""
    return HEARTS.sub("\u2665", INVISIBLE.sub("", words))


def runs(words, size, weight=NORMAL, italic=False):
    """[(text, font, is it an emoji?), ...], as the normal font has no emoji."""
    return [(part, emoji_font(round(size * 0.9)), True) if EMOJI.match(part) else (part, font(size, weight, italic), False)
            for part in EMOJI.split(words) if part]


def wrap_runs(words, size, width):
    """Lines of text that may have emoji. Words that are too long are cut."""
    length = lambda line: sum(face.getlength(part) for part, face, _ in runs(line, size))
    lines = [""]
    for word in words.split():
        longer = f"{lines[-1]} {word}".strip()
        if length(longer) <= width:
            lines[-1] = longer
            continue
        if lines[-1]:
            lines.append("")
        for letter in word:
            if lines[-1] and length(lines[-1] + letter) > width:
                lines.append("")
            lines[-1] += letter
    return lines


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


def card(draw, box, title="", fill=None):
    """The main box: a blue line with round corners."""
    draw.rounded_rectangle(box, 18, outline=BLUE, width=2, fill=fill)
    if title:
        text(draw, (box[0] + 14, box[1] + 18), title, 13, box[2] - box[0] - 26, "lm", BOLD, BLUE)
    return box


def row(draw, box):
    """One of several things below each other: a thin black line."""
    draw.rounded_rectangle(box, 13, outline=BLACK, width=1)


def pill(draw, position, words, size=15, width=240, anchor="mm", colour=BLUE):
    """A short text with a round line. anchor: lm, mm or rm, for the whole pill. Returns its width."""
    while size > 9 and draw.textlength(words, font(size, BOLD)) > width - 2 * size:
        size -= 1
    x, y = position
    wide, high = draw.textlength(words, font(size, BOLD)) + 2.1 * size, size * 0.93
    left = x - wide * {"l": 0, "m": 0.5, "r": 1}[anchor[0]]
    draw.rounded_rectangle((left, y - high, left + wide, y + high), high, outline=colour, width=2)
    draw.text((left + wide / 2, y), words, colour, font(size, BOLD), anchor="mm")
    return wide


def fact(draw, x, y, label, value, width, size=19):
    """A small blue label with its value below."""
    text(draw, (x, y - size * 0.68), label, 13, width, "mm", BOLD, BLUE)
    text(draw, (x, y + size * 0.5), value, size, width, "mm", BOLD)


def facts(draw, box, items, columns, size=19):
    """A card with [(label, value), ...]"""
    x0, y0, x1, y1 = card(draw, box)
    width, height = (x1 - x0 - 12) / columns, (y1 - y0 - 8) / -(-len(items) // columns)
    for i, (label, value) in enumerate(items):
        fact(draw, x0 + 6 + width * (i % columns + 0.5), y0 + 4 + height * (i // columns + 0.5), label, value, width - 8, size)


def star(draw, x, y, r):
    points = [(r if i % 2 == 0 else r * 0.3, math.radians(45 * i)) for i in range(8)]
    draw.polygon([(x + d * math.sin(a), y - d * math.cos(a)) for d, a in points], fill=BLUE)

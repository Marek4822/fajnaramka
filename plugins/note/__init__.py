"""A message typed on the website, as large as it fits."""
import re
from functools import lru_cache
from pathlib import Path

from flask import jsonify, request
from PIL import ImageFont

from eink import draw as d
from eink.fields import select
from eink.plugin import Plugin

LONGEST = 400
MARGIN = 44
EMOJI_FONT = str(Path(d.INTER).with_name("NotoEmoji.ttf"))
EMOJI = re.compile("([\U0001F000-\U0001FAFF\u2600-\u2712\u2714-\u27BF\u2B00-\u2BFF\u231A\u231B\u23E9-\u23FA\u2934\u2935\u203C\u2049])")
# Skin colours and the invisible joiners between emoji.
INVISIBLE = re.compile("[\uFE0E\uFE0F\u200D\u20E3\U0001F3FB-\U0001F3FF]")
# This font marks the colour of a heart with stripes. A solid one looks better in one ink.
HEARTS = re.compile("[\u2764\U0001F499-\U0001F49C\U0001F5A4\U0001F90D\U0001F90E\U0001F9E1\U0001FA75-\U0001FA77]")
COLOURS = {"black": d.BLACK, "blue": d.BLUE, "red": d.RED, "green": d.GREEN}


class Note(Plugin):
    name = "Note"
    description = "Write a message and it appears on the frame."
    mode = "graphic"
    settings = [
        select("colour", "Letters", [("black", "Black"), ("blue", "Blue"), ("red", "Red"), ("green", "Green")]),
        select("paper", "Paper", [("white", "White"), ("yellow", "Yellow")]),
        select("align", "Place", [("middle", "In the middle"), ("left", "On the left")]),
    ]

    def render(self, size):
        return self._page(self.state.get("words", ""), size)

    def preview(self, size, values):
        return self._page(values.get("words", self.state.get("words", ""))[:LONGEST], size)     # while typing

    def _page(self, words, size):
        words = HEARTS.sub("\u2665", INVISIBLE.sub("", words)).strip()
        if not words:
            return None
        self.caption = " ".join(words.split())[:80]
        options = self.options
        image, draw = d.canvas(size)
        if options["paper"] == "yellow":
            draw.rectangle((0, 0, *size), fill=d.YELLOW)
        letters, lines = largest(draw, words, size[0] - 2 * MARGIN, size[1] - 2 * MARGIN)
        height = letters * 1.25
        y = (size[1] - height * len(lines)) / 2 + height / 2
        for line in lines:
            x = MARGIN if options["align"] == "left" else (size[0] - length(draw, line, letters)) / 2
            for part, font in parts(line, letters):
                draw.text((x, y), part, COLOURS[options["colour"]], font, anchor="lm")
                x += draw.textlength(part, font)
            y += height
        return image

    def routes(self, blueprint):
        @blueprint.get("/words")
        def get_words():
            return jsonify(words=self.state.get("words", ""), longest=LONGEST)

        @blueprint.put("/words")
        def put_words():
            words = (request.get_json(silent=True) or {}).get("words")
            if not isinstance(words, str) or not words.strip():
                raise ValueError("Write something first.")
            if len(words) > LONGEST:
                raise ValueError(f"That is too long ({LONGEST} letters at most).")
            self.state.update(words=words.strip())
            return get_words()


@lru_cache(maxsize=32)
def emoji_font(size):
    font = ImageFont.truetype(EMOJI_FONT, size)
    font.set_variation_by_axes([600])
    return font


def parts(line, size):
    """The line in pieces, each with the font that has its characters."""
    return [(part, emoji_font(round(size * 0.9)) if EMOJI.match(part) else d.font(size, d.BOLD))
            for part in EMOJI.split(line) if part]


def length(draw, line, size):
    return sum(draw.textlength(part, font) for part, font in parts(line, size))


def wrapped(draw, words, size, width, break_words):
    """Lines, or None if a word is wider than the paper."""
    lines = []
    for paragraph in words.splitlines():
        line = ""
        for word in paragraph.split():
            longer = f"{line} {word}".strip()
            if length(draw, longer, size) <= width:
                line = longer
                continue
            if line:
                lines.append(line)
            line = word
            while length(draw, line, size) > width:
                if not break_words:
                    return None
                cut = next(i for i in range(len(line) - 1, 0, -1) if i == 1 or length(draw, line[:i], size) <= width)
                lines.append(line[:cut])
                line = line[cut:]
        lines.append(line)
    return lines


def largest(draw, words, width, height):
    """(size, lines) of the largest letters that fit. Halves the range, as a Pi Zero is slow."""
    low, high, best = 16, 170, None
    while low <= high:
        size = (low + high) // 2
        lines = wrapped(draw, words, size, width, False)
        if lines and len(lines) * size * 1.25 <= height:
            best, low = (size, lines), size + 1
        else:
            high = size - 1
    if best:
        return best
    for size in (40, 30, 24, 20, 16):       # a very long word, such as a web address
        lines = wrapped(draw, words, size, width, True)
        if len(lines) * size * 1.25 <= height:
            break
    return size, lines[:int(height // (size * 1.25))]

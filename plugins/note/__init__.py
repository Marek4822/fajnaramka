"""A message typed on the website, as large as it fits, with formatted text.

A text is a list of lines, and a line is a list of pieces with their format:
    [[{"t": "Milk ", "b": True}, {"t": "today!", "c": "red", "z": "large"}], [], ...]
b bold, i italic, u underlined, s crossed out, h marked, c colour, z size.
"""
import json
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
LINE = 1.25         # height of a line, in letter sizes
EMOJI_FONT = str(Path(d.INTER).with_name("NotoEmoji.ttf"))
EMOJI = re.compile("([\U0001F000-\U0001FAFF\u2600-\u2712\u2714-\u27BF\u2B00-\u2BFF\u231A\u231B\u23E9-\u23FA\u2934\u2935\u203C\u2049])")
# Skin colours and the invisible joiners between emoji.
INVISIBLE = re.compile("[\uFE0E\uFE0F\u200D\u20E3\U0001F3FB-\U0001F3FF]")
# This font marks the colour of a heart with stripes. A solid one looks better in one ink.
HEARTS = re.compile("[\u2764\U0001F499-\U0001F49C\U0001F5A4\U0001F90D\U0001F90E\U0001F9E1\U0001FA75-\U0001FA77]")
COLOURS = {"black": d.BLACK, "blue": d.BLUE, "red": d.RED, "green": d.GREEN}
SIZES = {"small": 0.65, "large": 1.6}


class Note(Plugin):
    name = "Note"
    description = "Write a message and it appears on the frame."
    mode = "graphic"
    settings = [
        select("colour", "Letters", [("black", "Black"), ("blue", "Blue"), ("red", "Red"), ("green", "Green")]),
        select("paper", "Paper", [("white", "White"), ("yellow", "Yellow")]),
        select("align", "Place", [("middle", "In the middle"), ("left", "On the left")]),
    ]

    @property
    def lines(self):
        if "lines" in self.state:
            return self.state["lines"]
        # Before there was formatting, everything was bold.
        return [[{"t": line, "b": True}] if line else [] for line in self.state.get("words", "").splitlines()]

    def render(self, size):
        return self._page(self.lines, size)

    def preview(self, size, values):        # while typing
        if "lines" not in values:
            return self.render(size)
        try:
            return self._page(clean(json.loads(values["lines"])), size)
        except json.JSONDecodeError:
            raise ValueError("This text cannot be read") from None

    def _page(self, lines, size):
        lines = [[{**piece, "t": HEARTS.sub("\u2665", INVISIBLE.sub("", piece["t"]))} for piece in line] for line in lines]
        words = " ".join(plain(lines).split())
        if not words:
            return None
        self.caption = words[:80]
        options = self.options
        image, draw = d.canvas(size)
        yellow = options["paper"] == "yellow"
        if yellow:
            draw.rectangle((0, 0, *size), fill=d.YELLOW)
        letters, rows = largest(lines, size[0] - 2 * MARGIN, size[1] - 2 * MARGIN)
        y = (size[1] - sum(height(row) for row in rows) * letters) / 2
        for row in rows:
            x = MARGIN if options["align"] == "left" else (size[0] - sum(length(p, letters) for p in row)) / 2
            tall = height(row) * letters
            baseline = y + tall / 2 + 0.36 * tall / LINE        # letters are 0.72 high
            for piece in joined(row):
                x = draw_piece(draw, x, baseline, piece, letters, COLOURS[piece.get("c") or options["colour"]],
                               d.WHITE if yellow else d.YELLOW)
            y += tall
        return image

    def routes(self, blueprint):
        @blueprint.get("/text")
        def get_text():
            return jsonify(lines=self.lines, longest=LONGEST)

        @blueprint.put("/text")
        def put_text():
            lines = clean((request.get_json(silent=True) or {}).get("lines"))
            while lines and not plain(lines[:1]).strip():
                lines.pop(0)
            while lines and not plain(lines[-1:]).strip():
                lines.pop()
            if not lines:
                raise ValueError("Write something first.")
            self.state.update(lines=lines)
            return get_text()


def plain(lines):
    return "\n".join("".join(piece["t"] for piece in line) for line in lines)


def clean(lines):
    """Checks a text from the website and keeps only what is known."""
    if not isinstance(lines, list) or not all(isinstance(line, list) for line in lines) \
            or not all(isinstance(p, dict) and isinstance(p.get("t"), str) for line in lines for p in line):
        raise ValueError("This text cannot be read")
    if len(plain(lines)) > LONGEST:
        raise ValueError(f"That is too long ({LONGEST} letters at most).")
    result = []
    for line in lines:
        result.append([])
        for piece in line:
            kept = {"t": re.sub(r"\s", " ", piece["t"]), **{key: True for key in "biush" if piece.get(key) is True}}
            if isinstance(piece.get("c"), str) and piece["c"] in COLOURS:
                kept["c"] = piece["c"]
            if isinstance(piece.get("z"), str) and piece["z"] in SIZES:
                kept["z"] = piece["z"]
            if kept["t"]:
                result[-1].append(kept)
    return result


# --- measuring and drawing ---

@lru_cache(maxsize=32)
def emoji_font(size):
    font = ImageFont.truetype(EMOJI_FONT, size)
    font.set_variation_by_axes([600])
    return font


def factor(piece):
    return SIZES.get(piece.get("z"), 1)


def height(row):
    return LINE * max(map(factor, row), default=1)


def parts(piece, letters):
    """[(text, font, is it an emoji?), ...]"""
    size = max(round(letters * factor(piece)), 8)
    font = d.font(size, 780 if piece.get("b") else d.NORMAL, bool(piece.get("i")))
    return [(part, emoji_font(round(size * 0.9)), True) if EMOJI.match(part) else (part, font, False)
            for part in EMOJI.split(piece["t"]) if part]


def length(piece, letters):
    return sum(font.getlength(part) for part, font, _ in parts(piece, letters))


def draw_piece(draw, x, baseline, piece, letters, colour, marker):
    """Returns where the next piece starts."""
    size, end = letters * factor(piece), x + length(piece, letters)
    if piece.get("h"):
        draw.rectangle((x - size * 0.06, baseline - size * 0.92, end + size * 0.06, baseline + size * 0.25), fill=marker)
    start = x
    for part, font, emoji in parts(piece, letters):
        draw.text((x, baseline - 0.36 * size if emoji else baseline), part, colour, font, anchor="lm" if emoji else "ls")
        x += font.getlength(part)
    thick = max(size * 0.065, 2)
    for wanted, middle in (("u", 0.15), ("s", -0.27)):
        if piece.get(wanted):
            y = baseline + size * middle
            draw.rectangle((start, y - thick / 2, end, y + thick / 2), fill=colour)
    return end


def joined(row):
    """Neighbours with the same format as one piece, so that lines and markers have no gaps."""
    result = []
    for piece in row:
        if result and {**result[-1], "t": ""} == {**piece, "t": ""}:
            result[-1] = {**piece, "t": result[-1]["t"] + piece["t"]}
        else:
            result.append(piece)
    return result


def words_of(line):
    """[(pieces of the space before, pieces of the word), ...]. One word can have several formats."""
    words, space, word = [], [], []
    for piece in line:
        for part in re.split(r"(\s+)", piece["t"]):
            if not part:
                continue
            if part.isspace():
                if word:
                    words.append((space, word))
                    space, word = [], []
                space = space + [{**piece, "t": part}]
            else:
                word = word + [{**piece, "t": part}]
    return words + [(space, word)] if word else words


def wrapped(lines, letters, width, break_words):
    """Rows of pieces, or None if a word is wider than the paper."""
    measure = lambda pieces: sum(length(piece, letters) for piece in pieces)
    rows = []
    for line in lines:
        row, used = [], 0
        for space, word in words_of(line):
            wide = measure(word)
            if wide > width:
                if not break_words:
                    return None
                bits = [(space if not i else [], [{**piece, "t": letter}])
                        for i, (piece, letter) in enumerate((p, c) for p in word for c in p["t"])]
            else:
                bits = [(space, word)]
            for space, word in bits:
                gap, wide = measure(space) if row else 0, measure(word)
                if row and used + gap + wide > width:
                    rows.append(row)
                    row, used, gap = [], 0, 0
                row = row + (space if row else []) + word
                used += gap + wide
        rows.append(row)
    return rows


def largest(lines, width, tall):
    """(letters, rows) with the largest letters that fit. Halves the range, as a Pi Zero is slow."""
    low, high, best = 16, 170, None
    while low <= high:
        letters = (low + high) // 2
        rows = wrapped(lines, letters, width, False)
        if rows and sum(map(height, rows)) * letters <= tall:
            best, low = (letters, rows), letters + 1
        else:
            high = letters - 1
    if best:
        return best
    for letters in (40, 30, 24, 20, 16, 12):        # a very long word, such as a web address
        rows = wrapped(lines, letters, width, True)
        if sum(map(height, rows)) * letters <= tall:
            break
    while sum(map(height, rows)) * letters > tall:
        rows.pop()
    return letters, rows

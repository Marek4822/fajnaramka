"""The moon as it looks tonight, and when the next phases are.

moon.jpg is made from NASA's CGI Moon Kit (public domain):
https://svs.gsfc.nasa.gov/4720
"""
import datetime
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from eink.draw import BLACK, BLUE, BOLD, THIN, YELLOW, canvas, card, day_and_month, text
from eink.fields import select
from eink.plugin import Plugin

from .phase import UTC, elongation, illumination, next_time

WORDS = {
    "en": {"names": ["New moon", "Waxing crescent", "First quarter", "Waxing gibbous",
                     "Full moon", "Waning gibbous", "Last quarter", "Waning crescent"],
           "title": "MOON PHASE", "lit": "{}% lit", "next": "COMING UP", "today": "today", "one": "tomorrow", "in": "in {} days"},
    "pl": {"names": ["Nów", "Przybywający sierp", "Pierwsza kwadra", "Przybywający garb",
                     "Pełnia", "Ubywający garb", "Ostatnia kwadra", "Ubywający sierp"],
           "title": "FAZA KSIĘŻYCA", "lit": "Oświetlony w {}%", "next": "NADCHODZĄCE FAZY", "today": "dziś", "one": "jutro", "in": "za {} dni"},
}


class Moon(Plugin):
    name = "Moon phase"
    description = "The moon as it looks today, and the next full moon."
    mode = "graphic"
    settings = [select("language", "Language", [("en", "English"), ("pl", "Polski")])]

    def render(self, size):
        language = self.options["language"]
        words = WORDS[language]
        now = datetime.datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
        today = datetime.datetime.now().date()
        angle = elongation(now)
        name = words["names"][phase_number(angle)]
        lit = words["lit"].format(round(100 * illumination(angle)))
        self.caption = f"{name}, {lit}"

        image, draw = canvas(size)
        wide = size[0] > size[1]
        width = 390
        left, top = (18, 45) if wide else (45, 20)
        disc = Image.new("L", (width, width))
        ImageDraw.Draw(disc).ellipse((0, 0, width - 1, width - 1), fill=255)
        image.paste(self.dither(photo(angle, width)), (left, top), disc.point(lambda v: 255 * (v > 127)))
        draw.ellipse((left, top, left + width - 1, top + width - 1), outline=BLACK, width=2)

        x0, x1 = (434, 782) if wide else (20, 460)
        y = 14 if wide else 424
        text(draw, (x0, y + 14), f"{words['title']}  ·  {day_and_month(today, language).upper()}", 15, x1 - x0, "lm", BOLD, BLUE)
        text(draw, (x0, y + 56), name, 44, x1 - x0, "lm", THIN)
        text(draw, (x0, y + 98), lit, 24, x1 - x0, "lm")

        box = card(draw, (x0, y + 128, x1, size[1] - 14), words["next"])
        row = (box[3] - box[1] - 36) / 4
        coming = sorted((next_time(target, now), target) for target in (0, 90, 180, 270))
        for i, (moment, target) in enumerate(coming):
            middle = box[1] + 34 + row * (i + 0.5)
            draw.line((x0 + 14, middle - row / 2, x1 - 14, middle - row / 2), fill=BLACK)
            symbol(draw, x0 + 38, middle, 19, target)
            date = moment.astimezone().date()
            days = (date - today).days
            when = words["today"] if days <= 0 else words["one"] if days == 1 else words["in"].format(days)
            text(draw, (x0 + 70, middle - 11), words["names"][target // 45], 19, x1 - x0 - 180, "lm", BOLD)
            text(draw, (x0 + 70, middle + 13), day_and_month(date, language), 17, x1 - x0 - 180, "lm")
            text(draw, (x1 - 16, middle), when, 18, 100, "rm")
        return image


def phase_number(angle):
    """0-7. The four exact phases last about a day, the ones between them the rest."""
    nearest = round(angle / 90)
    if abs(angle - nearest * 90) <= 7:
        return nearest % 4 * 2
    return int(angle // 90) * 2 + 1


def lit_mask(angle, width):
    """White where the sun shines, as seen from the northern half of the earth."""
    mask = Image.new("L", (width, width))
    draw = ImageDraw.Draw(mask)
    edge, r = math.cos(math.radians(angle)), width / 2
    for y in range(width):
        half = math.sqrt(max(r * r - (y + 0.5 - r) ** 2, 0))
        start, end = (half * edge, half) if angle < 180 else (-half, -half * edge)
        if end - start > 0.5:
            draw.line((r + start, y, r + end, y), fill=255)
    return mask


def photo(angle, width):
    with Image.open(Path(__file__).with_name("moon.jpg")) as surface:
        surface = surface.convert("L").resize((width, width), Image.Resampling.LANCZOS)
    # Lit parts keep a bright rim, or the soft shadow edge would eat a thin crescent.
    mask = lit_mask(angle, width).filter(ImageFilter.GaussianBlur(3))
    return Image.composite(surface, Image.new("L", surface.size, 0), mask).convert("RGB")


def symbol(draw, x, y, r, angle):
    """Small moon: black, with the lit part in yellow."""
    size = 2 * r + 1
    mask = lit_mask(angle, size)
    draw.ellipse((x - r, y - r, x + r, y + r), fill=BLACK)
    draw.bitmap((x - r, y - r), mask.point(lambda v: 255 * (v > 127)).convert("1"), fill=YELLOW)
    draw.ellipse((x - r, y - r, x + r, y + r), outline=BLACK, width=2)

"""The moon tonight, when it rises and sets, and how it looks in the next week.

moon.jpg is made from NASA's CGI Moon Kit (public domain):
https://svs.gsfc.nasa.gov/4720
"""
import datetime
import logging
import math
import re
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from eink import net
from eink.draw import BLACK, BLUE, BOLD, DAYS, WHITE, YELLOW, canvas, day_and_month, font
from eink.draw import text as write
from eink.fields import select, text
from eink.plugin import Plugin

from .phase import UTC, age, illumination, next_crossing, next_time, position

log = logging.getLogger(__name__)
PLACES = "https://geocoding-api.open-meteo.com/v1/search"
RETRY_AFTER = 10 * 60
WARSAW = {"en": "Warsaw", "pl": "Warszawa"}
WORDS = {
    "en": {"names": ["New moon", "Waxing crescent", "First quarter", "Waxing gibbous",
                     "Full moon", "Waning gibbous", "Last quarter", "Waning crescent"],
           "signs": ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo", "Libra", "Scorpio", "Sagittarius",
                     "Capricorn", "Aquarius", "Pisces"],
           "lit": "{}% lit", "rise": "Rises", "set": "Sets", "days": ["today", "tomorrow", "in 2 days", "in 3 days"],
           "light": "LIGHTING", "sign": "ZODIAC SIGN", "age": "AGE", "distance": "DISTANCE", "full": "FULL MOON",
           "new": "NEW MOON", "day": "{} day", "more days": "{} days", "week": "NEXT 7 DAYS"},
    "pl": {"names": ["Nów", "Przybywający sierp", "Pierwsza kwadra", "Przybywający garb",
                     "Pełnia", "Ubywający garb", "Ostatnia kwadra", "Ubywający sierp"],
           "signs": ["Baran", "Byk", "Bliźnięta", "Rak", "Lew", "Panna", "Waga", "Skorpion", "Strzelec",
                     "Koziorożec", "Wodnik", "Ryby"],
           "lit": "Oświetlony w {}%", "rise": "Wschód", "set": "Zachód", "days": ["dziś", "jutro", "za 2 dni", "za 3 dni"],
           "light": "OŚWIETLENIE", "sign": "ZNAK ZODIAKU", "age": "WIEK", "distance": "ODLEGŁOŚĆ", "full": "PEŁNIA",
           "new": "NÓW", "day": "{} dzień", "more days": "{} dni", "week": "NASTĘPNE 7 DNI"},
}
# x, y and size of the spots on the drawn moon, all from -1 to 1
SPOTS = [(-.4, -.46, .23), (-.12, -.6, .12), (.45, -.5, .16), (-.86, -.02, .2), (-.3, .1, .09), (.72, .12, .24),
         (.5, .3, .1), (-.52, .56, .2), (.1, .84, .22), (.22, -.1, .07), (.08, .42, .06), (.12, -.92, .14)]


class Moon(Plugin):
    name = "Moon phase"
    description = "The moon tonight, when it rises and sets, and the next 7 days."
    mode = "graphic"
    settings = [
        select("moon", "Moon", [("drawn", "Drawn"), ("photo", "Photo")]),
        text("place", "Place", default="Warsaw", max_length=100,
             help="For moonrise and moonset. A city, or coordinates such as 52.23,21.01"),
        select("language", "Language", [("en", "English"), ("pl", "Polski")]),
    ]

    def setup(self):
        self.failed, self.retry_at = None, 0

    def render(self, size):
        language = self.options["language"]
        words = WORDS[language]
        now = datetime.datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
        angle = position(now)[3]
        name = words["names"][phase_number(angle)]
        self.caption = f"{name}, {words['lit'].format(round(100 * illumination(angle)))}"
        place = self._place(self.options["place"].strip(), language)

        image, draw = canvas(size)
        if size[0] > size[1]:
            self._tonight(image, draw, (14, 12, 434, 466), now, name, words, place)
            self._week(draw, (456, 12, 786, 466), now, words, place)
        else:
            self._tonight(image, draw, (14, 14, 466, 470), now, name, words, place)
            self._week(draw, (14, 484, 466, 786), now, words, place)
        return image

    def _place(self, wanted, language):
        """{"name", "at": [latitude, longitude]} or None. Asks only once for every place."""
        if wanted.lower() in ("warsaw", "warszawa"):
            return {"name": WARSAW[language], "at": [52.23, 21.01]}
        numbers = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*[,; ]\s*(-?\d+(?:\.\d+)?)", wanted)
        if numbers:
            at = [float(n) for n in numbers.groups()]
            return {"name": wanted, "at": at} if abs(at[0]) <= 90 and abs(at[1]) <= 180 else None
        asked, now = [wanted, language], time.time()
        if self.state.get("asked") == asked:
            return self.state["place"]
        if not wanted or (self.failed == asked and self.retry_at - RETRY_AFTER <= now < self.retry_at):
            return None
        try:
            found = net.get_json(PLACES, {"name": wanted, "count": 1, "language": language}).get("results")
            place = {"name": found[0]["name"], "at": [found[0]["latitude"], found[0]["longitude"]]} if found else None
        except (net.NetError, KeyError, TypeError, AttributeError) as error:
            log.warning("could not look up the place: %s", error)
            self.failed, self.retry_at = asked, now + RETRY_AFTER
            return None
        self.state.update(asked=asked, place=place)
        return place

    def _tonight(self, image, draw, box, now, name, words, place):
        x0, y0, x1, y1 = box
        middle, r = (x0 + x1) // 2, 112
        longitude, _, distance, angle = position(now)
        south = bool(place and place["at"][0] < 0)
        if self.options["moon"] == "photo":
            disc = Image.new("L", (2 * r, 2 * r))
            ImageDraw.Draw(disc).ellipse((0, 0, 2 * r - 1, 2 * r - 1), fill=255)
            picture = photo(angle, 2 * r)
            image.paste(self.dither(picture.rotate(180) if south else picture), (middle - r, y0),
                        disc.point(lambda v: 255 * (v > 127)))
            draw.ellipse((middle - r, y0, middle + r, y0 + 2 * r), outline=BLACK, width=2)
        else:
            drawn_moon(image, middle, y0 + r, r, angle, south)
        for x, y, size in ((-162, 34, 8), (-128, 196, 5), (150, 24, 5), (186, 52, 6), (126, 206, 6)):
            star(draw, middle + x, y0 + y, size)

        if place:
            today = now.astimezone().replace(hour=0, minute=0)
            rise = next_crossing(today.astimezone(UTC), *place["at"], rising=True)
            down = next_crossing(rise or today.astimezone(UTC), *place["at"], rising=False)
            for x, key, moment in ((x0 + 46, "rise", rise), (x1 - 46, "set", down)):
                arrow(draw, x, y0 + 86, up=key == "rise")
                moment = moment and (moment + datetime.timedelta(seconds=30)).astimezone()
                write(draw, (x, y0 + 118), moment.strftime("%H:%M") if moment else "–", 25, 92, "mm", BOLD)
                write(draw, (x, y0 + 142), words[key], 15, 92, "mm", BOLD, BLUE)
                if moment:
                    write(draw, (x, y0 + 161), words["days"][(moment.date() - today.date()).days], 15, 92, "mm")
            half = min(draw.textlength(place["name"], font(15, BOLD)), 240) / 2 + 16
            draw.rounded_rectangle((middle - half, y0 + 236, middle + half, y0 + 264), 14, outline=BLUE, width=2)
            write(draw, (middle, y0 + 250), place["name"], 15, 240, "mm", BOLD, BLUE)
        write(draw, (middle, y0 + 290), name, 38, x1 - x0, "mm", BOLD)

        draw.rounded_rectangle((x0, y0 + 322, x1, y1), 18, outline=BLUE, width=2)
        days = int(age(now))
        date = lambda target: day_and_month(next_time(target, now).astimezone(), self.options["language"])
        facts = [("light", f"{round(100 * illumination(angle))}%"), ("sign", words["signs"][int(longitude // 30)]),
                 ("age", words["day" if days == 1 else "more days"].format(days)),
                 ("distance", f"{distance:,.0f} km".replace(",", " ")), ("full", date(180)), ("new", date(0))]
        width, height = (x1 - x0 - 12) / 3, (y1 - y0 - 322 - 8) / 2
        for i, (key, value) in enumerate(facts):
            x, y = x0 + 6 + width * (i % 3 + 0.5), y0 + 326 + height * (i // 3 + 0.5)
            write(draw, (x, y - 13), words[key], 13, width - 8, "mm", BOLD, BLUE)
            write(draw, (x, y + 9), value, 19, width - 8, "mm", BOLD)

    def _week(self, draw, box, now, words, place):
        x0, y0, x1, y1 = box
        language = self.options["language"]
        write(draw, (x0 + 4, y0 + 9), words["week"], 14, x1 - x0, "lm", BOLD, BLUE)
        row = (y1 - y0 - 24 + 6) / 7
        for i in range(7):
            moment = now + datetime.timedelta(days=i + 1)
            local, angle = moment.astimezone(), position(moment)[3]
            top = round(y0 + 24 + row * i)
            bottom = round(top + row - 6)
            middle, r = (top + bottom) // 2, min((bottom - top) // 2 - 5, 21)
            draw.rounded_rectangle((x0, top, x1, bottom), 13, outline=BLACK, width=1)
            day = DAYS[language][local.weekday()].capitalize()
            date, share = day_and_month(local, language), f"{round(100 * illumination(angle))}%"
            if row > 50:
                write(draw, (x0 + 16, middle - 10), day, 19, 160, "lm", BOLD)
                write(draw, (x0 + 16, middle + 12), date, 15, 160, "lm")
            else:
                write(draw, (x0 + 16, middle), day, 19, 130, "lm", BOLD)
                write(draw, (x0 + 160, middle), date, 16, 140, "lm")
            write(draw, (x1 - 74, middle), share, 24, 80, "rm", BOLD)
            symbol(draw, x1 - 36, middle, r, angle, bool(place and place["at"][0] < 0))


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


def drawn_moon(image, x, y, r, angle, south):
    """Yellow with white spots where the sun shines, blue in the shadow."""
    width = 2 * r + 1
    moon = Image.new("RGB", (width, width), BLUE)
    lit = Image.new("RGB", (width, width), YELLOW)
    draw = ImageDraw.Draw(lit)
    for across, down, size in SPOTS:
        out = math.hypot(across, down)
        flat = math.sqrt(1 - out * out)         # a globe: narrower towards the edge
        points = []
        for i in range(48):
            a, b = size * flat * math.cos(i * math.pi / 24), size * math.sin(i * math.pi / 24)
            points.append((r + r * (across + (a * across - b * down) / out), r + r * (down + (a * down + b * across) / out)))
        draw.polygon(points, fill=WHITE)
    moon.paste(lit, (0, 0), lit_mask(angle, width).point(lambda v: 255 * (v > 127)))
    disc = Image.new("1", (width, width))
    ImageDraw.Draw(disc).ellipse((0, 0, width - 1, width - 1), fill=1)
    if south:
        moon = moon.rotate(180)
    image.paste(moon, (x - r, y - r), disc)
    ImageDraw.Draw(image).ellipse((x - r, y - r, x + r, y + r), outline=BLACK, width=3)


def symbol(draw, x, y, r, angle, south):
    """Small moon: blue, with the lit part in yellow."""
    mask = lit_mask(angle, 2 * r + 1).point(lambda v: 255 * (v > 127))
    draw.ellipse((x - r, y - r, x + r, y + r), fill=BLUE)
    draw.bitmap((x - r, y - r), (mask.rotate(180) if south else mask).convert("1"), fill=YELLOW)
    draw.ellipse((x - r, y - r, x + r, y + r), outline=BLACK, width=2 if r > 15 else 1)


def star(draw, x, y, r):
    points = [(r if i % 2 == 0 else r * 0.3, math.radians(45 * i)) for i in range(8)]
    draw.polygon([(x + d * math.sin(a), y - d * math.cos(a)) for d, a in points], fill=BLUE)


def arrow(draw, x, y, up):
    """An arrow that leaves or meets the horizon."""
    tip, end = (y - 14, y + 4) if up else (y + 4, y - 14)
    turn = 7 if up else -7
    draw.line((x, tip, x, end), fill=BLUE, width=3)
    draw.line((x - 7, tip + turn, x, tip, x + 7, tip + turn), fill=BLUE, width=3)
    draw.line((x - 16, y + 11, x + 16, y + 11), fill=BLUE, width=3)

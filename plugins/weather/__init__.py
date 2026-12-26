"""Weather now and for three days, from https://www.weatherapi.com/docs/"""
import datetime
import time
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from eink import net
from eink.fields import select, text
from eink.plugin import Plugin, PluginError

from .icons import BLACK, KINDS, WHITE, YELLOW, draw_icon

API = "https://api.weatherapi.com/v1/forecast.json"
FRESH = 10 * 60             # ask again after this long
STILL_USABLE = 3 * 3600     # without internet, show the last answer this long
RED = (255, 0, 0)
FONT = str(Path(__file__).with_name("Inter.ttf"))
THIN, NORMAL, BOLD = 250, 500, 650

WORDS = {
    "en": {"days": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], "today": "Today", "now": "Now",
           "hours": "HOURLY FORECAST", "next": "3-DAY FORECAST", "high": "H", "low": "L",
           "feels": "FEELS LIKE", "wind": "WIND", "humidity": "HUMIDITY", "sunrise": "SUNRISE", "sunset": "SUNSET"},
    "pl": {"days": ["pon.", "wt.", "śr.", "czw.", "pt.", "sob.", "niedz."], "today": "Dziś", "now": "Teraz",
           "hours": "PROGNOZA GODZINOWA", "next": "PROGNOZA NA 3 DNI", "high": "Maks.", "low": "Min.",
           "feels": "ODCZUWALNA", "wind": "WIATR", "humidity": "WILGOTNOŚĆ", "sunrise": "WSCHÓD", "sunset": "ZACHÓD"},
}
PROBLEMS = {    # https://www.weatherapi.com/docs/error-codes/
    1002: "The key is missing. Put it in keys.txt, on the line weatherapi =",
    1006: "This place was not found. Check the spelling.",
    2006: "The key is not valid. Check the line weatherapi = in keys.txt.",
    2007: "The free requests for this month are used up.",
    2008: "This key has been disabled.",
}


class Weather(Plugin):
    name = "Weather"
    description = "The weather now and for three days."
    mode = "graphic"
    key = "weatherapi"
    key_url = "https://www.weatherapi.com/signup.aspx"
    settings = [
        text("place", "Place", default="Warsaw", max_length=100,
             help="A city, a postcode, or coordinates such as 52.23,21.01"),
        select("language", "Language", [("en", "English"), ("pl", "Polski")]),
        select("units", "Units", [("metric", "°C and km/h"), ("imperial", "°F and mph")]),
    ]

    def setup(self):
        self.cache = None       # (what was asked, when, answer)

    def _forecast(self, place, language):
        key, now = self.api_key(), time.time()
        asked = (key, place, language)
        age = now - self.cache[1] if self.cache and self.cache[0] == asked else None
        if age is not None and 0 <= age < FRESH:
            return self.cache[2]
        try:
            answer = net.get_json(API, {"key": key, "q": place, "days": 3, "lang": language})
            if not answer["forecast"]["forecastday"]:
                raise KeyError("forecastday")
        except net.NetError as error:
            code = ((error.body or {}).get("error") or {}).get("code") if isinstance(error.body, dict) else None
            if code in PROBLEMS:
                raise PluginError(PROBLEMS[code]) from None
            if age is not None and 0 <= age < STILL_USABLE:
                return self.cache[2]
            raise
        except (KeyError, TypeError):
            raise PluginError("The weather service sent an answer in an unknown format.") from None
        self.cache = (asked, now, answer)
        return answer

    def render(self, size):
        options = self.options
        place = options["place"].strip()
        if not place:
            raise PluginError("Fill in a place first.")
        answer = self._forecast(place, options["language"])
        words = WORDS[options["language"]]
        now, days = answer["current"], answer["forecast"]["forecastday"][:3]
        name, condition = answer["location"]["name"], now["condition"]["text"].strip()
        self.caption = f"{name}, {self._degrees(now, 'temp')}, {condition}"

        night = not now.get("is_day", 1)
        clear = KINDS.get(now["condition"]["code"]) in ("sun", "partly")
        # How dark the sky is at the top and at the bottom, and the cards on it.
        top, bottom, card = (1, 0.7, 0.55) if night else (0, 0.3, 0.6) if clear else (0.35, 0.6, 0.85)
        image = shade(size, top, bottom)
        self.card_fill = shade(size, card, card)
        self.image, self.draw = image, ImageDraw.Draw(image)
        self.draw.fontmode = "1"    # no in-between colours: the panel has only six inks

        if size[0] > size[1]:
            self._summary(150, 0, name, now, condition, days[0], words)
            self._details([(16, 262, 144, 358), (156, 262, 284, 358), (16, 370, 144, 466), (156, 370, 284, 466)],
                          now, days[0], words)
            self._hours((298, 14, 786, 214), answer, days, words, 8)
            self._days((298, 226, 786, 466), now, days, words)
        else:
            self._summary(240, 10, name, now, condition, days[0], words)
            self._hours((14, 268, 466, 440), answer, days, words, 7)
            self._days((14, 452, 466, 668), now, days, words)
            self._details([(14 + 115 * i, 680, 121 + 115 * i, 786) for i in range(4)], now, days[0], words)
        image, self.image, self.draw, self.card_fill = self.image, None, None, None
        return image

    # --- parts ---

    def _summary(self, middle, top, name, now, condition, today, words):
        self._text((middle, top + 36), name, 30, 270, "mm")
        # Centred on the number, so the degree sign hangs out to the right.
        number = self._degrees(now, "temp")[:-1]
        self._text((middle, top + 116), number, 118, 230, "mm", THIN)
        half = self.draw.textlength(number, font(118, THIN)) / 2
        self._text((middle + half + 2, top + 116), "°", 118, 100, "lm", THIN)
        lines = self._wrap(condition, font(20, NORMAL), 272)
        if len(lines) == 1:
            self._text((middle, top + 190), condition, 22, 272, "mm")
        else:
            self._text((middle, top + 182), lines[0], 20, 272, "mm")
            self._text((middle, top + 206), lines[1], 20, 272, "mm")
        self._text((middle, top + (222 if len(lines) == 1 else 235)), f"{words['high']} {self._degrees(today['day'], 'maxtemp')}   "
                                        f"{words['low']} {self._degrees(today['day'], 'mintemp')}", 20, 272, "mm")

    def _hours(self, box, answer, days, words, columns):
        x0, y0, x1, y1 = self._card(box, words["hours"])
        moment = local_time(answer)
        start = moment.replace(minute=0, second=0, microsecond=0)
        hours = {}
        for day in days:
            for hour in day.get("hour", []):
                hours[datetime.datetime.strptime(hour["time"], "%Y-%m-%d %H:%M")] = hour
        step = (x1 - x0) / columns
        middle = (y0 + 34 + y1) / 2
        for i in range(columns):
            when = start + datetime.timedelta(hours=2 * i)
            hour = {**answer["current"], **hours.get(when, {})} if i == 0 else hours.get(when)
            if not hour:
                break
            if i == 0:      # what is measured now beats what was forecast for now
                hour.update(answer["current"])
            x = x0 + step * (i + 0.5)
            self._text((x, middle - 50), words["now"] if i == 0 else f"{when.hour:02}", 18, step - 2, "mm", BOLD if i == 0 else NORMAL)
            code = (hour.get("condition") or {}).get("code")
            draw_icon(self.draw, code, x, middle - 5, 46, not hour.get("is_day", 1))
            wet = wet_chance(hour, "")
            if wet >= 20 and i:
                self._text((x, middle + 28), f"{wet}%", 14, step - 4, "mm", BOLD, YELLOW)
            self._text((x, middle + 52), self._degrees(hour, "temp"), 21, step - 2, "mm")

    def _days(self, box, now, days, words):
        x0, y0, x1, y1 = self._card(box, words["next"])
        low = min(self._number(day["day"], "mintemp") for day in days)
        high = max(self._number(day["day"], "maxtemp") for day in days)
        row = (y1 - y0 - 34) / len(days)
        left, right = x0 + 238, x1 - 68
        for i, day in enumerate(days):
            forecast, y = day["day"], y0 + 34 + row * (i + 0.5)
            self.draw.line((x0 + 14, y - row / 2, x1 - 14, y - row / 2), fill=WHITE)
            weekday = words["days"][datetime.date.fromisoformat(day["date"]).weekday()]
            self._text((x0 + 16, y), words["today"] if i == 0 else weekday, 21, 78, "lm", BOLD)
            wet = wet_chance(forecast)
            draw_icon(self.draw, forecast["condition"]["code"], x0 + 130, y - (9 if wet >= 20 else 0), 42)
            if wet >= 20:
                self._text((x0 + 130, y + 19), f"{wet}%", 14, 60, "mm", BOLD, YELLOW)
            self._text((left - 14, y), self._degrees(forecast, "mintemp"), 21, 60, "rm")
            self._text((x1 - 16, y), self._degrees(forecast, "maxtemp"), 21, 50, "rm")
            # The bar shows where this day lies between the coldest and warmest of all days.
            span = max(high - low, 1)
            at = lambda value: left + (right - left) * min(max((value - low) / span, 0), 1)
            self.draw.rounded_rectangle((left, y - 4, right, y + 4), 4, fill=BLACK)
            self._bar(at(self._number(forecast, "mintemp")), at(self._number(forecast, "maxtemp")), y,
                      forecast["mintemp_c"], forecast["maxtemp_c"])
            if i == 0:
                x = at(self._number(now, "temp"))
                self.draw.ellipse((x - 7, y - 7, x + 7, y + 7), fill=WHITE, outline=BLACK, width=2)

    def _bar(self, x0, x1, y, cold, warm):
        """White below 5 °C, yellow up to 22 °C, red above."""
        x1 = max(x1, x0 + 10)
        mask = Image.new("1", self.image.size)
        ImageDraw.Draw(mask).rounded_rectangle((x0, y - 4, x1, y + 4), 4, fill=1)
        colours = Image.new("RGB", self.image.size, WHITE)
        paint = ImageDraw.Draw(colours)
        for limit, colour in ((5, YELLOW), (22, RED)):
            if warm > limit:
                start = x0 + (x1 - x0) * max(limit - cold, 0) / max(warm - cold, 0.1)
                paint.rectangle((start, y - 5, x1 + 1, y + 5), fill=colour)
        self.image.paste(colours, mask=mask)

    def _details(self, boxes, now, today, words):
        metric = self.options["units"] == "metric"
        astro = today.get("astro", {})
        sun = "sunset" if now.get("is_day", 1) else "sunrise"
        wind = (round(now["wind_kph"]), "km/h") if metric else (round(now["wind_mph"]), "mph")
        for box, (title, value, unit) in zip(boxes, (
                (words["feels"], self._degrees(now, "feelslike"), ""), (words["wind"], str(wind[0]), wind[1]),
                (words["humidity"], f"{now['humidity']}%", ""), (words[sun], clock(astro.get(sun)), ""))):
            x0, y0, x1, y1 = self._card(box, title)
            y = (y0 + 28 + y1) / 2
            self._text((x0 + 12, y), value, 34, x1 - x0 - 20, "lm")
            if unit:
                self._text((x0 + 18 + self.draw.textlength(value, font(34, NORMAL)), y + 6), unit, 16, 50, "lm")

    # --- drawing ---

    def _card(self, box, title):
        mask = Image.new("1", self.image.size)
        ImageDraw.Draw(mask).rounded_rectangle(box, 18, fill=1)
        self.image.paste(self.card_fill, mask=mask)
        self._text((box[0] + 13, box[1] + 18), title, 13, box[2] - box[0] - 22, "lm", BOLD)
        return box

    def _text(self, position, words, size, width, anchor, weight=NORMAL, colour=WHITE):
        """One line, made smaller until it fits."""
        while size > 9 and self.draw.textlength(words, font(size, weight)) > width:
            size -= 1
        self.draw.text(position, words, colour, font(size, weight), anchor=anchor)

    def _wrap(self, words, face, width):
        """One line, or two if it is too long for one."""
        if self.draw.textlength(words, face) <= width:
            return [words]
        parts = words.split()
        ways = [(" ".join(parts[:i]), " ".join(parts[i:])) for i in range(1, len(parts))]
        return min(ways, key=lambda way: max(self.draw.textlength(line, face) for line in way), default=[words])

    def _degrees(self, source, field):
        return f"{round(self._number(source, field))}°"

    def _number(self, source, field):
        return source[field + ("_c" if self.options["units"] == "metric" else "_f")]


@lru_cache(maxsize=64)
def font(size, weight):
    face = ImageFont.truetype(FONT, size)
    face.set_variation_by_axes([min(max(size, 14), 32), weight])
    return face


@lru_cache(maxsize=8)
def _pattern(width, level):
    """One 4-pixel-high strip mixing blue with `level`/16 black, evenly spread."""
    order = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))
    data = b"".join(bytes((0, 0, 0 if order[y][x % 4] < level else 255)) for y in range(4) for x in range(width))
    return Image.frombytes("RGB", (width, 4), data)


def shade(size, top, bottom):
    """Blue that gets darker (0 = blue, 1 = black) from top to bottom. Only these two
    inks, because they are close in brightness, which hides the dots."""
    image = Image.new("RGB", size)
    for y in range(0, size[1], 4):
        image.paste(_pattern(size[0], round(16 * (top + (bottom - top) * y / size[1]))), (0, y))
    return image


def wet_chance(source, prefix="daily_"):
    return max(int(source.get(f"{prefix}chance_of_{what}") or 0) for what in ("rain", "snow"))


def local_time(answer):
    """The time at the place itself, which may be in another time zone."""
    try:
        return datetime.datetime.strptime(answer["location"]["localtime"], "%Y-%m-%d %H:%M")
    except (KeyError, TypeError, ValueError):
        return datetime.datetime.now()


def clock(value):
    """"07:42 AM" -> "07:42", "03:31 PM" -> "15:31"."""
    try:
        return datetime.datetime.strptime(value, "%I:%M %p").strftime("%H:%M")
    except (TypeError, ValueError):
        return "-"      # near the poles: "No sunrise"

"""Weather now and for three days, from https://www.weatherapi.com/docs/"""
import datetime
import time

from PIL import Image, ImageDraw

from eink import net
from eink.draw import BOLD, NORMAL, card, facts, font, pill, row
from eink.fields import select, text
from eink.plugin import Plugin, PluginError

from .icons import BLACK, BLUE, WHITE, YELLOW, draw_icon

API = "https://api.weatherapi.com/v1/forecast.json"
FRESH = 10 * 60             # ask again after this long
STILL_USABLE = 3 * 3600     # without internet, show the last answer this long
RED = (255, 0, 0)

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

        self.image = Image.new("RGB", size, WHITE)
        self.draw = ImageDraw.Draw(self.image)
        self.draw.fontmode = "1"    # no in-between colours: the panel has only six inks

        if size[0] > size[1]:
            self._summary(150, 0, name, now, condition, days[0], words)
            self._details((14, 256, 284, 466), 2, now, days[0], words)
            self._hours((298, 14, 786, 214), answer, days, words, 8)
            self._days((298, 226, 786, 466), now, days, words)
        else:
            self._summary(240, 10, name, now, condition, days[0], words)
            self._hours((14, 268, 466, 440), answer, days, words, 7)
            self._days((14, 452, 466, 668), now, days, words)
            self._details((14, 692, 466, 786), 4, now, days[0], words)
        image, self.image, self.draw = self.image, None, None
        return image

    # --- parts ---

    def _summary(self, middle, top, name, now, condition, today, words):
        pill(self.draw, (middle, top + 30), name, 16, 270)
        # Centred on the number, so the degree sign hangs out to the right.
        number = self._degrees(now, "temp")[:-1]
        self._text((middle, top + 112), number, 112, 210, "mm", BOLD)
        half = self.draw.textlength(number, font(112, BOLD)) / 2
        self._text((middle + half + 2, top + 112), "°", 112, 100, "lm", BOLD)
        lines = self._wrap(condition, font(20, BOLD), 272)
        for i, line in enumerate(lines):
            self._text((middle, top + (190 if len(lines) == 1 else 180 + 25 * i)), line, 22 if len(lines) == 1 else 20, 272, "mm", BOLD)
        self._text((middle, top + (220 if len(lines) == 1 else 231)), f"{words['high']} {self._degrees(today['day'], 'maxtemp')}   "
                                        f"{words['low']} {self._degrees(today['day'], 'mintemp')}", 18, 272, "mm")

    def _hours(self, box, answer, days, words, columns):
        x0, y0, x1, y1 = card(self.draw, box, words["hours"])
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
                self._text((x, middle + 28), f"{wet}%", 14, step - 4, "mm", BOLD, BLUE)
            self._text((x, middle + 52), self._degrees(hour, "temp"), 21, step - 2, "mm", BOLD)

    def _days(self, box, now, days, words):
        x0, y0, x1, y1 = box
        self._text((x0 + 4, y0 + 9), words["next"], 13, x1 - x0, "lm", BOLD, BLUE)
        low = min(self._number(day["day"], "mintemp") for day in days)
        high = max(self._number(day["day"], "maxtemp") for day in days)
        step = (y1 - y0 - 24 + 6) / len(days)
        left, right = x0 + 238, x1 - 68
        for i, day in enumerate(days):
            forecast, top = day["day"], y0 + 24 + step * i
            y = top + (step - 6) / 2
            row(self.draw, (x0, round(top), x1, round(top + step - 6)))
            weekday = words["days"][datetime.date.fromisoformat(day["date"]).weekday()]
            self._text((x0 + 16, y), words["today"] if i == 0 else weekday, 21, 78, "lm", BOLD)
            wet = wet_chance(forecast)
            draw_icon(self.draw, forecast["condition"]["code"], x0 + 130, y - (9 if wet >= 20 else 0), 42)
            if wet >= 20:
                self._text((x0 + 130, y + 19), f"{wet}%", 14, 60, "mm", BOLD, BLUE)
            self._text((left - 14, y), self._degrees(forecast, "mintemp"), 21, 60, "rm", BOLD)
            self._text((x1 - 16, y), self._degrees(forecast, "maxtemp"), 21, 50, "rm", BOLD)
            # The bar shows where this day lies between the coldest and warmest of all days.
            span = max(high - low, 1)
            at = lambda value: left + (right - left) * min(max((value - low) / span, 0), 1)
            self.draw.rounded_rectangle((left, y - 1, right, y + 1), 1, fill=BLACK)
            self._bar(at(self._number(forecast, "mintemp")), at(self._number(forecast, "maxtemp")), y,
                      forecast["mintemp_c"], forecast["maxtemp_c"])
            if i == 0:
                x = at(self._number(now, "temp"))
                self.draw.ellipse((x - 7, y - 7, x + 7, y + 7), fill=WHITE, outline=BLACK, width=2)

    def _bar(self, x0, x1, y, cold, warm):
        """Blue below 5 °C, yellow up to 22 °C, red above."""
        x1 = max(x1, x0 + 12)
        mask = Image.new("1", self.image.size)
        ImageDraw.Draw(mask).rounded_rectangle((x0, y - 6, x1, y + 6), 6, fill=1)
        colours = Image.new("RGB", self.image.size, BLUE)
        paint = ImageDraw.Draw(colours)
        for limit, colour in ((5, YELLOW), (22, RED)):
            if warm > limit:
                start = x0 + (x1 - x0) * max(limit - cold, 0) / max(warm - cold, 0.1)
                paint.rectangle((start, y - 7, x1 + 1, y + 7), fill=colour)
        self.image.paste(colours, mask=mask)
        self.draw.rounded_rectangle((x0, y - 6, x1, y + 6), 6, outline=BLACK, width=1)

    def _details(self, box, columns, now, today, words):
        astro = today.get("astro", {})
        sun = "sunset" if now.get("is_day", 1) else "sunrise"
        wind = f"{round(now['wind_kph'])} km/h" if self.options["units"] == "metric" else f"{round(now['wind_mph'])} mph"
        facts(self.draw, box, [(words["feels"], self._degrees(now, "feelslike")), (words["wind"], wind),
                               (words["humidity"], f"{now['humidity']}%"), (words[sun], clock(astro.get(sun)))],
              columns, 26 if columns == 2 else 22)

    # --- drawing ---

    def _text(self, position, words, size, width, anchor, weight=NORMAL, colour=BLACK):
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

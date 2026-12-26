"""Weather now and for three days, from https://www.weatherapi.com/docs/"""
import datetime
import time

from PIL import Image, ImageDraw

from eink import net
from eink.fields import select, text
from eink.plugin import Plugin, PluginError

from .icons import BLACK, BLUE, WHITE, YELLOW, draw_icon
from .scene import draw_scene

API = "https://api.weatherapi.com/v1/forecast.json"
RED = (255, 0, 0)
FRESH = 10 * 60             # ask again after this long
STILL_USABLE = 3 * 3600     # without internet, show the last answer this long

WORDS = {
    "en": {"days": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"], "today": "Today",
           "feels": "Feels like", "wind": "Wind", "humidity": "Humidity", "sunrise": "Sunrise", "sunset": "Sunset", "next": "Next 24 hours"},
    "pl": {"days": ["poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela"], "today": "dzisiaj",
           "feels": "Odczuwalna", "wind": "Wiatr", "humidity": "Wilgotność", "sunrise": "Wschód", "sunset": "Zachód", "next": "Najbliższe 24 godziny"},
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
        select("style", "Style", [("scene", "Illustrated"), ("simple", "Simple")]),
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
        image = Image.new("RGB", size, "white")
        self.draw = draw = ImageDraw.Draw(image)
        draw.fontmode = "1"     # no grey edges: the panel has no grey ink
        now = answer["current"]
        self.caption = f"{answer['location']['name']}, {self._degrees(now, 'temp')}, {now['condition']['text'].strip()}"
        layout = self._illustrated if options["style"] == "scene" else self._simple
        layout(draw, size, answer, WORDS[options["language"]])
        return image

    def _degrees(self, source, field):
        return f"{round(self._number(source, field))}°"

    def _number(self, source, field):
        return source[field + ("_c" if self.options["units"] == "metric" else "_f")]

    def _wind(self, now):
        metric = self.options["units"] == "metric"
        return f"{round(now['wind_kph'])} km/h" if metric else f"{round(now['wind_mph'])} mph"

    # --- illustrated ---

    def _illustrated(self, draw, size, answer, words):
        wide = size[0] > size[1]
        now, days = answer["current"], answer["forecast"]["forecastday"][:3]
        moment = local_time(answer)
        astro = days[0].get("astro", {})
        light, progress = daylight(moment, astro, now.get("is_day", 1))
        scene = (0, 0, size[0], 310 if wide else 450)
        draw_scene(draw, scene, now["condition"]["code"], light, progress, now["wind_kph"], now["temp_c"] <= 0)

        self._label((28, 38), answer["location"]["name"], 30, 360)
        self._label((24, 112), self._degrees(now, "temp"), 104, 330, outline=4)
        self._label((28, 186), now["condition"]["text"].strip(), 25, 360 if wide else 420)
        self._label((28, 217), f"{words['feels']} {self._degrees(now, 'feelslike')}   {words['wind']} {self._wind(now)}",
                    18, 360 if wide else 420, outline=2)

        top = scene[3]
        draw.rectangle((0, top, size[0], size[1]), fill=WHITE)
        draw.rectangle((0, top, size[0], top + 3), fill=BLACK)
        column = 132 if wide else size[0] // 3
        for i, day in enumerate(days):
            forecast, x = day["day"], column * i
            weekday = words["days"][datetime.date.fromisoformat(day["date"]).weekday()]
            self._text((x + column / 2, top + 24), words["today"] if i == 0 else weekday, BLACK, 17, column - 12, "mm", bold=True)
            draw_icon(draw, forecast["condition"]["code"], x + column / 2 - 36, top + 36, 72, WHITE)
            self._text((x + column / 2 - 5, top + 124), self._degrees(forecast, "maxtemp"), RED, 24, 56, "rm", bold=True)
            self._text((x + column / 2 + 7, top + 125), self._degrees(forecast, "mintemp"), BLUE, 20, 52, "lm")
            self._drop(x + column / 2 - 22, top + 150)
            self._text((x + column / 2 - 10, top + 150), f"{wet_chance(forecast)}%", BLUE, 16, 60, "lm")
            if i or wide:
                edge = x + column if wide else x
                draw.line((edge, top + 18, edge, top + 156), fill=BLACK)
        area = (column * 3 + 14, top + 12, size[0] - 16, size[1] - 6) if wide else (20, top + 172, size[0] - 20, size[1] - 6)
        self._curve(area, days, moment, words, f"{clock(astro.get('sunrise'))} - {clock(astro.get('sunset'))}")

    def _curve(self, area, days, moment, words, sun_times):
        """Temperature for the next 24 hours, with the chance of rain or snow below it."""
        draw, (x0, y0, x1, y1) = self.draw, area
        self._text((x0, y0 + 11), words["next"], BLACK, 16, (x1 - x0) * 0.55, "lm", bold=True)
        width = draw.textlength(sun_times, self.font(15))
        self._text((x1, y0 + 11), sun_times, BLACK, 15, 130, "rm")
        cx, cy = x1 - width - 15, y0 + 11
        draw.ellipse((cx - 6, cy - 6, cx + 6, cy + 6), fill=YELLOW, outline=BLACK, width=2)

        start = moment.replace(minute=0, second=0, microsecond=0)
        hours = []
        for day in days:
            for hour in day.get("hour", []):
                when = datetime.datetime.strptime(hour["time"], "%Y-%m-%d %H:%M")
                if start <= when <= start + datetime.timedelta(hours=24):
                    hours.append((when, self._number(hour, "temp"), wet_chance(hour, "")))
        if len(hours) < 2:
            return
        temps = [temp for _, temp, _ in hours]
        low, high = min(temps), max(temps)
        top, floor = y0 + 50, y1 - 22
        base = floor - 24       # the lowest temperature; the rest is room for the bars
        xs = [x0 + 14 + (x1 - x0 - 28) * i / (len(hours) - 1) for i in range(len(hours))]
        ys = [base - (temp - low) / max(high - low, 3) * (base - top) for temp in temps]
        points = list(zip(xs, ys))
        draw.polygon(points + [(xs[-1], floor), (xs[0], floor)], fill=YELLOW)
        half = (xs[1] - xs[0]) / 2 - 1
        for x, (_, _, wet) in zip(xs, hours):
            if wet >= 10:
                draw.rectangle((max(x - half, xs[0]), floor - 34 * wet / 100, min(x + half, xs[-1]), floor), fill=BLUE)
        draw.line(points, fill=RED, width=4, joint="curve")
        draw.line((xs[0], floor, xs[-1], floor), fill=BLACK, width=2)
        for x, (when, _, _) in zip(xs, hours):
            if when.hour % 6 == 0:
                draw.line((x, floor, x, floor + 5), fill=BLACK, width=2)
                self._text((min(max(x, x0 + 18), x1 - 18), floor + 14), f"{when.hour:02}:00", BLACK, 14, 60, "mm")
        marks = [(temps.index(high), RED)] + ([(temps.index(low), BLUE)] if round(low) != round(high) else [])
        for i, colour in marks:
            x, y = points[i]
            draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill=WHITE, outline=colour, width=3)
            self._text((min(max(x, x0 + 18), x1 - 18), y - 16), f"{round(temps[i])}°", colour, 17, 60, "mm", bold=True)

    def _label(self, position, words, size, width, outline=3):
        """White words with a black edge, readable on any sky."""
        while size > 12 and self.draw.textlength(words, self.font(size, True)) > width:
            size -= 1
        self.draw.text(position, words, WHITE, self.font(size, True), anchor="lm", stroke_width=outline, stroke_fill=BLACK)

    def _drop(self, x, y):
        self.draw.polygon([(x, y - 9), (x - 6, y + 1), (x + 6, y + 1)], fill=BLUE)
        self.draw.ellipse((x - 6, y - 5, x + 6, y + 7), fill=BLUE)

    # --- simple ---

    def _simple(self, draw, size, answer, words):
        wide = size[0] > size[1]
        degrees = self._degrees
        now, days = answer["current"], answer["forecast"]["forecastday"][:3]
        name, condition = answer["location"]["name"], now["condition"]["text"].strip()

        # Now
        width, height = (430, size[1]) if wide else (size[0], 400)
        night = not now.get("is_day", 1)
        colour = BLACK if night else BLUE
        draw.rectangle((0, 0, width - 1, height - 1), fill=colour)
        middle, top = width / 2, (height - 400) / 2
        self._text((middle, top + 45), name, WHITE, 34, width - 40, "mm", bold=True)
        draw_icon(draw, now["condition"]["code"], middle - 190, top + 95, 170, colour, night)
        self._text((middle + 98, top + 180), degrees(now, "temp"), WHITE, 104, 210, "mm", bold=True)
        self._text((middle, top + 305), condition, WHITE, 28, width - 40, "mm", bold=True)
        self._text((middle, top + 347), f"{words['feels']} {degrees(now, 'feelslike')}", WHITE, 22, width - 40, "mm")

        # Next days
        left, top, right = (width, 0, size[0]) if wide else (0, height, size[0])
        row = 112 if wide else 88
        for i, day in enumerate(days):
            y = top + 14 + row * i
            date = datetime.date.fromisoformat(day["date"])
            forecast = day["day"]
            title = words["today"] if i == 0 else words["days"][date.weekday()]
            icon = 80 if wide else 70
            draw_icon(draw, forecast["condition"]["code"], left + 18, y + (row - icon) / 2, icon, WHITE)
            self._text((left + 112, y + row / 2 - 17), title, BLACK, 22, 140, "lm", bold=True)
            draw.polygon([(left + 120, y + row / 2 + 6), (left + 113, y + row / 2 + 19), (left + 127, y + row / 2 + 19)], fill=BLUE)
            draw.ellipse((left + 112, y + row / 2 + 12, left + 128, y + row / 2 + 28), fill=BLUE)
            self._text((left + 136, y + row / 2 + 18), f"{wet_chance(forecast)}%", BLUE, 20, 100, "lm")
            self._text((right - 24, y + row / 2 - 14), degrees(forecast, "maxtemp"), RED, 32, 110, "rm", bold=True)
            self._text((right - 24, y + row / 2 + 20), degrees(forecast, "mintemp"), BLUE, 24, 110, "rm")
            draw.line((left + 20, y + row, right - 20, y + row), fill=BLACK)

        # Details
        y = top + 14 + row * 3
        astro = days[0].get("astro", {})
        details = [(words["wind"], self._wind(now)), (words["humidity"], f"{now['humidity']}%"),
                   (words["sunrise"], clock(astro.get("sunrise"))), (words["sunset"], clock(astro.get("sunset")))]
        half = (right - left - 40) / 2
        line = (size[1] - y) / 2
        for i, (label, value) in enumerate(details):
            x, middle = left + 20 + half * (i % 2), y + line * (i // 2) + line / 2
            self._text((x, middle - 11), label, BLACK, 16, half - 10, "lm")
            self._text((x, middle + 10), value, BLACK, 20, half - 10, "lm", bold=True)

    def _text(self, position, words, colour, size, width, anchor, bold=False):
        """One line, made smaller until it fits."""
        while size > 11 and self.draw.textlength(words, self.font(size, bold)) > width:
            size -= 1
        self.draw.text(position, words, colour, self.font(size, bold), anchor=anchor)


def clock(value):
    """"07:42 AM" -> "07:42", "03:31 PM" -> "15:31"."""
    try:
        return datetime.datetime.strptime(value, "%I:%M %p").strftime("%H:%M")
    except (TypeError, ValueError):
        return "-"      # near the poles: "No sunrise"


def wet_chance(source, prefix="daily_"):
    return max(int(source.get(f"{prefix}chance_of_{what}") or 0) for what in ("rain", "snow"))


def local_time(answer):
    """The time at the place itself, which may be in another time zone."""
    try:
        return datetime.datetime.strptime(answer["location"]["localtime"], "%Y-%m-%d %H:%M")
    except (KeyError, TypeError, ValueError):
        return datetime.datetime.now()


def daylight(moment, astro, is_day):
    """("day", "dusk" or "night", how far the sun or moon is on its way, 0-1).

    Goes in whole hours, so the display does not refresh just for the sun."""
    try:
        rise, down = (int(h) + int(m) / 60 for h, m in (clock(astro.get(k)).split(":") for k in ("sunrise", "sunset")))
    except ValueError:
        return ("day" if is_day else "night"), 0.5
    hour = moment.hour + 0.5
    if rise <= hour <= down:
        light = "dusk" if hour - rise < 1 or down - hour < 1 else "day"
        return light, (hour - rise) / max(down - rise, 1)
    return "night", min(max(((hour - down) % 24) / max(24 - (down - rise), 1), 0), 1)

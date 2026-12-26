"""Weather now and for three days, from https://www.weatherapi.com/docs/"""
import datetime
import time

from PIL import Image, ImageDraw

from eink import net
from eink.fields import select, text
from eink.plugin import Plugin, PluginError

from .icons import BLACK, BLUE, WHITE, draw_icon

API = "https://api.weatherapi.com/v1/forecast.json"
RED = (255, 0, 0)
FRESH = 10 * 60             # ask again after this long
STILL_USABLE = 3 * 3600     # without internet, show the last answer this long

WORDS = {
    "en": {"days": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"], "today": "Today",
           "feels": "Feels like", "wind": "Wind", "humidity": "Humidity", "sunrise": "Sunrise", "sunset": "Sunset"},
    "pl": {"days": ["poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela"], "today": "dzisiaj",
           "feels": "Odczuwalna", "wind": "Wiatr", "humidity": "Wilgotność", "sunrise": "Wschód", "sunset": "Zachód"},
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
        metric = options["units"] == "metric"
        now, days = answer["current"], answer["forecast"]["forecastday"][:3]
        degrees = lambda source, field: f"{round(source[field + ('_c' if metric else '_f')])}°".replace("-0°", "0°")

        image = Image.new("RGB", size, "white")
        self.draw = draw = ImageDraw.Draw(image)
        draw.fontmode = "1"     # no grey edges: the panel has no grey ink
        wide = size[0] > size[1]
        name = answer["location"]["name"]
        condition = now["condition"]["text"].strip()
        self.caption = f"{name}, {degrees(now, 'temp')}, {condition}"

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
            wet = max(int(forecast.get("daily_chance_of_rain") or 0), int(forecast.get("daily_chance_of_snow") or 0))
            draw.polygon([(left + 120, y + row / 2 + 6), (left + 113, y + row / 2 + 19), (left + 127, y + row / 2 + 19)], fill=BLUE)
            draw.ellipse((left + 112, y + row / 2 + 12, left + 128, y + row / 2 + 28), fill=BLUE)
            self._text((left + 136, y + row / 2 + 18), f"{wet}%", BLUE, 20, 100, "lm")
            self._text((right - 24, y + row / 2 - 14), degrees(forecast, "maxtemp"), RED, 32, 110, "rm", bold=True)
            self._text((right - 24, y + row / 2 + 20), degrees(forecast, "mintemp"), BLUE, 24, 110, "rm")
            draw.line((left + 20, y + row, right - 20, y + row), fill=BLACK)

        # Details
        y = top + 14 + row * 3
        astro = days[0].get("astro", {})
        wind = f"{round(now['wind_kph'])} km/h" if metric else f"{round(now['wind_mph'])} mph"
        details = [(words["wind"], wind), (words["humidity"], f"{now['humidity']}%"),
                   (words["sunrise"], clock(astro.get("sunrise"))), (words["sunset"], clock(astro.get("sunset")))]
        half = (right - left - 40) / 2
        line = (size[1] - y) / 2
        for i, (label, value) in enumerate(details):
            x, middle = left + 20 + half * (i % 2), y + line * (i // 2) + line / 2
            self._text((x, middle - 11), label, BLACK, 16, half - 10, "lm")
            self._text((x, middle + 10), value, BLACK, 20, half - 10, "lm", bold=True)
        return image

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

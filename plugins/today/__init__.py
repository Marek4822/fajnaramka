"""Today's date in big type. Also a short example of a drawn (not photo) plugin."""
import calendar
import datetime

from eink.draw import BLACK, BLUE, BOLD, DAYS, GREEN, MONTHS, NORMAL, RED, WHITE, canvas, card, facts, font, pill, row, star, text
from eink.fields import select, toggle
from eink.plugin import Plugin

from .holidays import holidays

INK = {"red": RED, "blue": BLUE, "green": GREEN, "black": BLACK}
# On its own a Polish month has another ending than in a date.
MONTH = {"en": MONTHS["en"], "pl": ["styczeń", "luty", "marzec", "kwiecień", "maj", "czerwiec", "lipiec", "sierpień",
                                    "wrzesień", "październik", "listopad", "grudzień"]}
WORDS = {"en": ("WEEK", "DAY OF YEAR", "DAYS LEFT"), "pl": ("TYDZIEŃ", "DZIEŃ ROKU", "ZOSTAŁO DNI")}


class Today(Plugin):
    name = "Today"
    description = "The date and this month, with Polish holidays."
    mode = "graphic"
    settings = [
        select("language", "Language", [("en", "English"), ("pl", "Polski")]),
        select("colour", "Colour", [("red", "Red"), ("blue", "Blue"), ("green", "Green"), ("black", "Black")]),
        toggle("holidays", "Mark Polish holidays", default=True),
    ]

    def render(self, size):
        today, language = datetime.date.today(), self.options["language"]
        colour = INK[self.options["colour"]]
        marked = {date.day: names[list(WORDS).index(language)] for date, names in sorted(holidays(today.year).items())
                  if date.month == today.month} if self.options["holidays"] else {}
        self.caption = f"{today.day} {MONTHS[language][today.month - 1]} {today.year}"

        image, draw = canvas(size)
        if size[0] > size[1]:
            self._day(draw, (14, 14, 394, 466), today, language, colour, marked)
            self._month(draw, (410, 14, 786, 466), today, language, colour, marked)
        else:
            self._day(draw, (14, 14, 466, 408), today, language, colour, marked)
            self._month(draw, (14, 420, 466, 786), today, language, colour, marked)
        return image

    @staticmethod
    def _day(draw, box, today, language, colour, marked):
        x0, y0, x1, y1 = box
        middle, end = (x0 + x1) / 2, y1 - 84
        pill(draw, (middle, y0 + 18), f"{MONTH[language][today.month - 1].capitalize()} {today.year}", 17, 300)
        holiday = marked.get(today.day)
        name = end - (72 if holiday else 46)
        text(draw, (middle, (y0 + 34 + name - 22) / 2), str(today.day), 220 if y1 > 450 else 180, 300, "mm", BOLD, colour)
        text(draw, (middle, name), DAYS[language][today.weekday()].capitalize(), 38, x1 - x0, "mm", BOLD)
        if holiday:
            text(draw, (middle, name + 38), holiday, 20, x1 - x0, "mm", BOLD, RED)
        for x, y, r in ((-164, 62, 8), (-150, 196, 5), (152, 52, 5), (166, 178, 8)):
            star(draw, middle + x, y0 + y, r)
        number, total = today.timetuple().tm_yday, 366 if calendar.isleap(today.year) else 365
        facts(draw, (x0, end, x1, y1), list(zip(WORDS[language], (str(today.isocalendar()[1]), str(number), str(total - number)))), 3, 22)

    @staticmethod
    def _month(draw, box, today, language, colour, marked):
        x0, y0, x1, y1 = box
        line = 36
        bottom = y1 - line * len(marked) - (4 if marked else 0)
        card(draw, (x0, y0, x1, bottom))
        weeks = calendar.monthcalendar(today.year, today.month)
        width, height = (x1 - x0 - 20) / 7, (bottom - y0 - 16) / (len(weeks) + 1)
        r, letters = min(20, height / 2 - 1), min(20, round(height * 0.62))
        at = lambda column, line: (x0 + 10 + width * (column + 0.5), y0 + 8 + height * (line + 0.5))
        for column, day in enumerate(DAYS[language]):
            text(draw, at(column, 0), day[:2].capitalize(), 15, width, "mm", BOLD, BLUE)
        for number, week in enumerate(weeks, 1):
            for column, day in enumerate(week):
                if not day:
                    continue
                x, y = at(column, number)
                fill, bold = colour if column == 6 else BLACK, False
                if day in marked:       # a red ring, so it also differs from Sundays
                    draw.ellipse((x - r, y - r, x + r, y + r), outline=RED, width=3)
                    fill, bold = RED, True
                if day == today.day:
                    draw.ellipse((x - r, y - r, x + r, y + r), fill=colour)
                    fill, bold = WHITE, True
                draw.text((x, y), str(day), fill, font(letters, BOLD if bold else NORMAL), anchor="mm")
        for i, (day, name) in enumerate(marked.items()):
            top = y1 - line * (len(marked) - i) + 5
            row(draw, (x0, top, x1, top + line - 6))
            text(draw, (x0 + 38, top + 15), str(day), 17, 30, "rm", BOLD, RED)
            text(draw, (x0 + 50, top + 15), name, 17, x1 - x0 - 64, "lm")

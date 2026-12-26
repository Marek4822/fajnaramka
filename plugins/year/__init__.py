"""The whole year as squares, like the activity chart on GitHub."""
import datetime

from eink.draw import BLACK, BLUE, BOLD, GREEN, RED, THIN, WHITE, canvas, day_and_month, text
from eink.fields import select
from eink.plugin import Plugin

MONTHS = {"en": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(),
          "pl": "sty lut mar kwi maj cze lip sie wrz paź lis gru".split()}
WEEKDAYS = {"en": ("Mon", "Wed", "Fri", "Sun"), "pl": ("pon.", "śr.", "pt.", "niedz.")}


class Year(Plugin):
    name = "Year in days"
    description = "Every day of the year as a square, and how many are left."
    mode = "graphic"
    settings = [select("language", "Language", [("en", "English"), ("pl", "Polski")])]

    def render(self, size):
        today, language = datetime.date.today(), self.options["language"]
        first, last = datetime.date(today.year, 1, 1), datetime.date(today.year, 12, 31)
        total, number, left = (last - first).days + 1, (today - first).days + 1, (last - today).days
        headline = days_left(left, language)
        self.caption = f"{today.year}: {headline}"

        image, draw = canvas(size)
        wide = size[0] > size[1]
        text(draw, (20, 40), headline, 50 if wide else 46, 480 if wide else 440, "lm", THIN)
        numbers = f"{number} / {total}  ·  {100 * number // total}%"
        if wide:
            text(draw, (780, 27), str(today.year), 22, 240, "rm", BOLD)
            text(draw, (780, 54), numbers, 18, 240, "rm", BOLD, BLUE)
        else:
            text(draw, (20, 86), f"{day_and_month(today, language)} {today.year}", 20, 250, "lm", BOLD)
            text(draw, (460, 86), numbers, 18, 200, "rm", BOLD, BLUE)

        # Too many weeks for one row at a readable size, so the year is split.
        parts, top = (2, 78) if wide else (3, 112)
        months = 12 // parts
        height = (size[1] - top - 6) / parts
        step = int(min((height - 24) / 7, (size[0] - 74) / (27 if wide else 19)))
        for part in range(parts):
            start = datetime.date(today.year, 1 + part * months, 1)
            end = datetime.date(today.year, months * (part + 1) + 1, 1) if part < parts - 1 else last + datetime.timedelta(days=1)
            monday = start - datetime.timedelta(days=start.weekday())
            x0, y0 = 58, top + height * part + 20
            for row, name in zip((0, 2, 4, 6), WEEKDAYS[language]):
                text(draw, (50, y0 + step * (row + 0.5) - 1), name, 13, 46, "rm")
            day = start
            while day < end:
                x, y = x0 + (day - monday).days // 7 * step, y0 + day.weekday() * step
                if day.day == 1:
                    column = x if day.weekday() == 0 else x + step      # first full week, as on GitHub
                    text(draw, (column if day != start else x, y0 - 11), MONTHS[language][day.month - 1], 14, 60, "lm", BOLD)
                box = (x, y, x + step - 4, y + step - 4)
                if day < today:
                    draw.rounded_rectangle(box, 4, fill=GREEN)
                elif day == today:
                    draw.rounded_rectangle((x - 1, y - 1, x + step - 3, y + step - 3), 4, fill=RED, outline=BLACK, width=2)
                else:
                    draw.rounded_rectangle(box, 4, fill=WHITE, outline=BLACK, width=1)
                day += datetime.timedelta(days=1)
        return image


def days_left(left, language):
    if language == "en":
        return "Last day of the year" if not left else f"{left} day{'s' if left != 1 else ''} left"
    if left == 0:
        return "Ostatni dzień roku"
    if left == 1:
        return "Został 1 dzień"
    few = left % 10 in (2, 3, 4) and left % 100 not in (12, 13, 14)
    return f"{'Zostały' if few else 'Zostało'} {left} dni"

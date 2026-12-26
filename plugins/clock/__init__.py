"""A clock with several faces.

E-ink needs about half a minute to change, so a refresh starts that much early:
the new time appears just when it is true.
"""
import datetime
import math
import time

from eink.draw import BLACK, BLUE, BOLD, DAYS, NORMAL, RED, WHITE, canvas, card, day_and_month, font, pill, star, text
from eink.fields import select, toggle
from eink.plugin import Plugin

from .words import in_words


class Clock(Plugin):
    name = "Clock"
    description = "The time, in the style you like."
    mode = "graphic"
    settings = [
        select("style", "Style", [("classic", "Classic, with numbers"), ("station", "Railway station"),
                                  ("digital", "Digital"), ("flip", "Flip clock"), ("big", "Big and colourful"),
                                  ("words", "In words")]),
        select("every", "Change every", [(5, "5 minutes"), (10, "10 minutes"), (15, "15 minutes"),
                                         (30, "30 minutes"), (60, "1 hour")],
               help="The screen flashes at every change. The panel should not change more often than every 3 minutes."),
        toggle("date", "Show the date", default=True),
        select("hours", "Hours", [(24, "14:00"), (12, "2:00")]),
        select("language", "Language", [("en", "English"), ("pl", "Polski")]),
    ]

    def next_refresh(self, rendered):
        """Just before the next full 5, 10, ... minutes of the local clock."""
        step, early = self.options["every"] * 60, self.engine.refresh_seconds
        shift = time.localtime(rendered).tm_gmtoff % step
        mark = math.floor((rendered + early + shift) / step + 1) * step - shift
        return mark - early

    def render(self, size):
        # The time at which the picture will be ready. 5 s to spare, so it is never a minute behind.
        now = datetime.datetime.fromtimestamp(time.time() + self.engine.refresh_seconds + 5)
        image, draw = canvas(size)
        self.caption = f"{now:%H:%M}"
        getattr(self, "_" + self.options["style"])(draw, size, now)
        return image

    def _date(self, now):
        language = self.options["language"]
        return f"{DAYS[language][now.weekday()]}, {day_and_month(now, language)}"

    def _digits(self, now):
        if self.options["hours"] == 24:
            return f"{now:%H}", f"{now:%M}"
        return str(now.hour % 12 or 12), f"{now:%M}"

    @staticmethod
    def _same_size(draw, pattern, largest, width, weight):
        """Size at which any time fits, so the digits never jump. 4 is the widest digit."""
        while draw.textlength(pattern, font(largest, weight)) > width:
            largest -= 1
        return largest

    def _date_line(self, draw, size, now, y):
        if self.options["date"]:
            pill(draw, (size[0] / 2, y), self._date(now), 26, size[0] - 40)

    # --- with hands ---

    def _dial_place(self, draw, size, now):
        """Centre and radius of the dial; puts the date next to it."""
        width, height = size
        if not self.options["date"]:
            return width / 2, height / 2, min(size) / 2 - 14
        language = self.options["language"]
        weekday, date = DAYS[language][now.weekday()], day_and_month(now, language)
        if width > height:
            card(draw, (510, 90, 770, 390))
            pill(draw, (640, 134), weekday, 22, 236)
            text(draw, (640, 238), str(now.day), 130, 230, "mm", BOLD)
            text(draw, (640, 342), date.split(" ", 1)[1], 32, 230, "mm", BOLD)
            for x, y, r in ((530, 48, 9), (566, 24, 5), (748, 56, 6), (536, 436, 6), (736, 428, 9)):
                star(draw, x, y, r)
            return 240, 240, 226
        card(draw, (40, 520, 440, 740))
        pill(draw, (240, 570), weekday, 24, 370)
        text(draw, (240, 662), date, 60, 370, "mm", BOLD)
        return 240, 256, 226

    def _classic(self, draw, size, now):
        cx, cy, r = self._dial_place(draw, size, now)
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=BLACK, width=6)
        for i in range(60):
            _tick(draw, cx, cy, i * 6, r - 14, r - (30 if i % 5 == 0 else 21), 5 if i % 5 == 0 else 2, BLACK)
        for hour in range(1, 13):
            a = math.radians(hour * 30)
            draw.text((cx + math.sin(a) * r * 0.75, cy - math.cos(a) * r * 0.75), str(hour), BLACK,
                      font(round(r * 0.17), NORMAL), anchor="mm")
        hour, minute = _angles(now)
        _hand(draw, cx, cy, hour, r * 0.5, r * 0.1, 13, BLACK)
        _hand(draw, cx, cy, minute, r * 0.8, r * 0.1, 8, BLUE)
        _dot(draw, cx, cy, 11, BLACK)
        _dot(draw, cx, cy, 4, WHITE)

    def _station(self, draw, size, now):
        cx, cy, r = self._dial_place(draw, size, now)
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=BLACK, width=10)
        for i in range(60):
            big = i % 5 == 0
            _tick(draw, cx, cy, i * 6, r - 20, r - (68 if big else 34), 15 if big else 5, BLACK)
        hour, minute = _angles(now)
        _hand(draw, cx, cy, hour, r * 0.6, r * 0.2, 24, BLACK)
        _hand(draw, cx, cy, minute, r * 0.87, r * 0.2, 17, BLACK)
        _dot(draw, cx, cy, 17, RED)

    # --- with digits ---

    def _digital(self, draw, size, now):
        hours, minutes = self._digits(now)
        middle = size[1] / 2 - (30 if self.options["date"] else 0)
        used = self._same_size(draw, "44:44", 290, size[0] - 60, BOLD)
        wide = size[0] > size[1]
        card(draw, (14, middle - (150 if wide else 110), size[0] - 15, middle + (150 if wide else 110)))
        text(draw, (size[0] / 2, middle), f"{hours}:{minutes}", used, size[0], "mm", BOLD)
        self._date_line(draw, size, now, middle + (150 if wide else 110) + 52)

    def _flip(self, draw, size, now):
        gap, margin = 14, 24
        width = (size[0] - 2 * margin - gap) / 2
        height = min(size[1] - (130 if self.options["date"] else 50), width * 1.05)
        top = (size[1] - height - (70 if self.options["date"] else 0)) / 2
        used = self._same_size(draw, "44", round(height * 0.88), width - 40, BOLD)
        for i, digits in enumerate(self._digits(now)):
            x = margin + i * (width + gap)
            draw.rounded_rectangle((x, top, x + width, top + height), 30, outline=BLUE, width=4)
            text(draw, (x + width / 2, top + height / 2), digits, used, width, "mm", BOLD)
            middle = top + height / 2       # the fold
            draw.rectangle((x + 5, middle - 4, x + width - 5, middle + 4), fill=WHITE)
            draw.line((x, middle, x + width, middle), fill=BLUE, width=3)
            for side in (x, x + width):
                draw.rounded_rectangle((side - 6, middle - 17, side + 6, middle + 17), 5, fill=BLUE)
        self._date_line(draw, size, now, top + height + 52)

    def _big(self, draw, size, now):
        hours, minutes = self._digits(now)
        room = 80 if self.options["date"] else 0
        if size[0] > size[1]:
            middle, half = (size[1] - room) / 2, size[0] / 2
            used = self._same_size(draw, "44", 360, half - 30, 850)
            text(draw, (half - 8, middle), hours, used, half, "rm", 850, BLUE)
            text(draw, (half + 8, middle), minutes, used, half, "lm", 850, RED)
        else:
            used = self._same_size(draw, "44", 360, size[0] - 40, 850)
            text(draw, (size[0] / 2, (size[1] - room) * 0.27), hours, used, size[0], "mm", 850, BLUE)
            text(draw, (size[0] / 2, (size[1] - room) * 0.74), minutes, used, size[0], "mm", 850, RED)
        self._date_line(draw, size, now, size[1] - 50)

    # --- in words ---

    def _words(self, draw, size, now):
        """Only full five minutes have a name, so this one rounds."""
        lines = in_words(now.hour, now.minute, self.options["language"])
        room = 90 if self.options["date"] else 20
        letters = 110
        while letters > 20 and (any(draw.textlength(line, font(letters, BOLD)) > size[0] - 70 for line, _ in lines)
                                or letters * 1.2 * len(lines) > size[1] - room - 20):
            letters -= 2
        height = letters * 1.2
        y = (size[1] - room - height * len(lines)) / 2 + height / 2 + 10
        for line, is_hour in lines:
            draw.text((36, y), line, RED if is_hour else BLACK, font(letters, BOLD if is_hour else NORMAL), anchor="lm")
            y += height
        if self.options["date"]:
            pill(draw, (36, size[1] - 45), self._date(now), 24, size[0] - 72, "lm")


def _angles(now):
    return (now.hour % 12 + now.minute / 60) * 30, now.minute * 6


def _point(cx, cy, angle, distance, aside=0):
    a = math.radians(angle)
    return cx + math.sin(a) * distance + math.cos(a) * aside, cy - math.cos(a) * distance + math.sin(a) * aside


def _tick(draw, cx, cy, angle, outer, inner, width, colour):
    half = width / 2
    draw.polygon([_point(cx, cy, angle, d, s) for d, s in ((outer, -half), (outer, half), (inner, half), (inner, -half))], fill=colour)


def _hand(draw, cx, cy, angle, length, tail, width, colour):
    _tick(draw, cx, cy, angle, length, -tail, width, colour)
    _dot(draw, *_point(cx, cy, angle, length), width / 2, colour)
    _dot(draw, *_point(cx, cy, angle, -tail), width / 2, colour)


def _dot(draw, x, y, r, colour):
    draw.ellipse((x - r, y - r, x + r, y + r), fill=colour)

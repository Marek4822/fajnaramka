"""Today's date in big type. Also a short example of a drawn (not photo) plugin."""
import calendar
import datetime

from PIL import Image, ImageDraw

from eink.fields import select, toggle
from eink.plugin import Plugin

from .holidays import holidays

NAMES = {
    "en": (["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
           ["January", "February", "March", "April", "May", "June", "July", "August",
            "September", "October", "November", "December"]),
    "pl": (["poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela"],
           ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia",
            "września", "października", "listopada", "grudnia"]),
}
INK = {"red": (255, 0, 0), "blue": (0, 0, 255), "green": (0, 255, 0), "black": (0, 0, 0)}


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
        today = datetime.date.today()
        days, months = NAMES[self.options["language"]]
        colour = INK[self.options["colour"]]
        language = list(NAMES).index(self.options["language"])
        marked = {date.day: names[language] for date, names in sorted(holidays(today.year).items())
                  if date.month == today.month} if self.options["holidays"] else {}
        self.caption = f"{today.day} {months[today.month - 1]} {today.year}"

        image = Image.new("RGB", size, "white")
        draw = ImageDraw.Draw(image)
        draw.fontmode = "1"     # no grey edges: the panel has no grey ink
        wide = size[0] > size[1]
        block = (0, 0, 400, size[1]) if wide else (0, 0, size[0], 400)
        draw.rectangle(block, fill=colour)
        cx, cy = block[2] / 2, block[3] / 2
        if today.day in marked:
            cy -= 22        # room for the holiday's name
        draw.text((cx, cy - 135), days[today.weekday()], "white", self.font(42, True), anchor="mm")
        draw.text((cx, cy + 5), str(today.day), "white", self.font(210, True), anchor="mm")
        draw.text((cx, cy + 145), months[today.month - 1], "white", self.font(42), anchor="mm")

        if today.day in marked:
            self._line(draw, (cx, cy + 194), marked[today.day], "white", 24, 380, "mm")

        weeks = calendar.monthcalendar(today.year, today.month)
        area = (400, 0, size[0], size[1]) if wide else (0, 400, size[0], size[1])
        cell_w, cell_h = 50, 46 if wide else 38
        line_h = 26
        height = cell_h * (len(weeks) + 1) + (14 + line_h * len(marked) if marked else 0)
        left = (area[0] + area[2]) / 2 - cell_w * 3
        top = (area[1] + area[3] - height) / 2 + cell_h / 2
        for column, day in enumerate(days):
            draw.text((left + column * cell_w, top), day[:2], "black", self.font(18, True), anchor="mm")
        for row, week in enumerate(weeks, 1):
            for column, day in enumerate(week):
                if not day:
                    continue
                x, y = left + column * cell_w, top + row * cell_h
                fill, bold = colour if column == 6 else "black", False
                if day in marked:       # a red ring, so it also differs from Sundays
                    draw.ellipse((x - 18, y - 18, x + 18, y + 18), outline=INK["red"], width=3)
                    fill, bold = INK["red"], True
                if day == today.day:
                    draw.ellipse((x - 18, y - 18, x + 18, y + 18), fill=colour)
                    fill, bold = "white", True
                draw.text((x, y), str(day), fill, self.font(20, bold), anchor="mm")

        y = top + cell_h * (len(weeks) + 0.5) + 14 + line_h / 2
        for day, name in marked.items():
            draw.text((left + 14, y), str(day), INK["red"], self.font(18, True), anchor="rm")
            self._line(draw, (left + 26, y), name, "black", 18, area[2] - left - 40, "lm")
            y += line_h
        return image

    def _line(self, draw, position, words, fill, size, width, anchor):
        """One line of text, made smaller if it would not fit."""
        while size > 11 and draw.textlength(words, self.font(size)) > width:
            size -= 1
        draw.text(position, words, fill, self.font(size), anchor=anchor)

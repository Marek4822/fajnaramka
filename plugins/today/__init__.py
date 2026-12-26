"""Today's date in big type. Also a short example of a drawn (not photo) plugin."""
import calendar
import datetime

from PIL import Image, ImageDraw

from eink.fields import select
from eink.plugin import Plugin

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
    description = "The date, with a small calendar of this month."
    mode = "graphic"
    settings = [
        select("language", "Language", [("en", "English"), ("pl", "Polski")]),
        select("colour", "Colour", [("red", "Red"), ("blue", "Blue"), ("green", "Green"), ("black", "Black")]),
    ]

    def render(self, size):
        today = datetime.date.today()
        days, months = NAMES[self.options["language"]]
        colour = INK[self.options["colour"]]
        self.caption = f"{today.day} {months[today.month - 1]} {today.year}"

        image = Image.new("RGB", size, "white")
        draw = ImageDraw.Draw(image)
        draw.fontmode = "1"     # no grey edges: the panel has no grey ink
        wide = size[0] > size[1]
        block = (0, 0, 400, size[1]) if wide else (0, 0, size[0], 400)
        draw.rectangle(block, fill=colour)
        cx, cy = block[2] / 2, block[3] / 2
        draw.text((cx, cy - 135), days[today.weekday()], "white", self.font(42, True), anchor="mm")
        draw.text((cx, cy + 5), str(today.day), "white", self.font(210, True), anchor="mm")
        draw.text((cx, cy + 145), months[today.month - 1], "white", self.font(42), anchor="mm")

        cell_w, cell_h = 48, 46
        weeks = calendar.monthcalendar(today.year, today.month)
        area = (400, 0, size[0], size[1]) if wide else (0, 400, size[0], size[1])
        left = (area[0] + area[2]) / 2 - cell_w * 3
        top = (area[1] + area[3]) / 2 - cell_h * len(weeks) / 2 + cell_h / 2
        for column, day in enumerate(days):
            draw.text((left + column * cell_w, top - cell_h), day[:2], "black", self.font(18, True), anchor="mm")
        for row, week in enumerate(weeks):
            for column, day in enumerate(week):
                x, y = left + column * cell_w, top + row * cell_h
                if day == today.day:
                    draw.ellipse((x - 21, y - 21, x + 21, y + 21), fill=colour)
                if day:
                    fill = "white" if day == today.day else colour if column == 6 else "black"
                    draw.text((x, y), str(day), fill, self.font(21, day == today.day), anchor="mm")
        return image

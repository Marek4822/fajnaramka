"""Birthdays and other dates: a photo or a few words that appear by themselves on that day."""
import datetime
import math
import threading
import time
import uuid

from flask import jsonify, request, send_from_directory
from PIL import Image, ImageDraw

from eink import draw as d
from eink import imaging
from eink.fields import select
from eink.plugin import Plugin

MOST, LONGEST = 100, 200
MAX_SIDE = 1600


class Special(Plugin):
    name = "Special days"
    description = "A photo or a wish that appears by itself on a birthday or another date."
    mode = "graphic"
    settings = [
        select("when", "On that day", [("only", "Show only this, all day"), ("turns", "Take turns with the carousel")]),
        select("language", "Language", [("en", "English"), ("pl", "Polski")]),
    ]

    def setup(self):
        self.lock = threading.Lock()
        self.folder = self.data_dir / "photos"
        self.folder.mkdir(exist_ok=True)

    @property
    def days(self):
        return self.state.get("days", [])       # [{"id", "date", "yearly", "words", "photo": file name or None}]

    def today(self):
        today = datetime.date.today()
        return [day for day in self.days if next_date(day, today) == today]

    def wish(self):
        return ("only" if self.options["when"] == "only" else "normal") if self.today() else "skip"

    def next_refresh(self, rendered):
        """Two on the same day take turns, every hour."""
        return (rendered // 3600 + 1) * 3600 if len(self.today()) > 1 else math.inf

    def render(self, size):
        days = self.today()
        return self._page(days[int(time.time() // 3600) % len(days)], size) if days else None

    def preview(self, size, values):
        """What is being typed, or else the next one."""
        if "date" in values:
            known = next((day for day in self.days if day["id"] == values.get("day")), {})
            day = {**check(values), "photo": known.get("photo") if values.get("photo") == "keep" else None}
            return self._page(day, size) if day["words"] or day["photo"] else None
        coming = self._sorted()
        return self._page(coming[0], size) if coming else None

    def _sorted(self):
        """Next one first; those that are over at the end."""
        today = datetime.date.today()
        return sorted(self.days, key=lambda day: next_date(day, today) or datetime.date.max)

    def _page(self, day, size):
        words = d.readable(day["words"])
        self.caption = words[:80] or self.name
        image, draw = d.canvas(size)
        width, height = size
        if not day["photo"]:
            d.card(draw, (14, 14, width - 15, height - 15))
            date = next_date(day, datetime.date.today()) or datetime.date.fromisoformat(day["date"])
            d.pill(draw, (width / 2, 58), d.day_and_month(date, self.options["language"]), 20, width - 120)
            self._words(draw, words, (44, 92, width - 44, height - 40), 130)
            return image
        with Image.open(self.folder / day["photo"]) as photo:
            image.paste(self.dither(imaging.fit(photo, size, "fill")))
        if words:
            letters, lines = self._largest(words, width - 90, 110, 34)
            wide = max(length(line, letters) for line in lines) + 48
            tall = len(lines) * letters * 1.25 + 22
            box = ((width - wide) / 2, height - 16 - tall, (width + wide) / 2, height - 16)
            draw = ImageDraw.Draw(image)
            draw.fontmode = "1"
            d.card(draw, box, fill=d.WHITE)
            self._words(draw, words, (box[0] + 20, box[1] + 8, box[2] - 20, box[3] - 8), letters)
        return image

    @staticmethod
    def _largest(words, width, height, largest):
        for letters in range(largest, 13, -2):
            lines = d.wrap_runs(words, letters, width, d.BOLD)
            # Rather smaller than a word cut in two.
            whole = max(length(word, letters) for word in words.split()) <= width or letters <= 40
            if whole and len(lines) * letters * 1.25 <= height:
                break
        return letters, lines

    def _words(self, draw, words, box, largest):
        x0, y0, x1, y1 = box
        letters, lines = self._largest(words, x1 - x0, y1 - y0, largest)
        y = (y0 + y1) / 2 - (len(lines) - 1) * letters * 0.625
        for line in lines:
            x = (x0 + x1 - length(line, letters)) / 2
            for part, font, _ in d.runs(line, letters, d.BOLD):
                draw.text((x, y), part, d.BLACK, font, anchor="lm")
                x += font.getlength(part)
            y += letters * 1.25

    # --- website ---

    def _save(self, id):
        form = request.form
        new = check(form)
        upload = request.files.get("file")
        picture = imaging.open_upload(upload.stream, MAX_SIDE)[0] if upload else None
        with self.lock:
            old = next((day for day in self.days if day["id"] == id), None)
            if id and not old:
                raise ValueError("This day is gone. Reload the page.")
            photo = old["photo"] if old and form.get("photo") == "keep" else None
            if not (new["words"] or picture or photo):
                raise ValueError("Write something or choose a photo.")
            if next_date(new, datetime.date.today()) is None:
                raise ValueError("That day is over. Choose a later date, or every year.")
            if not old and len(self.days) >= MOST:
                raise ValueError(f"The list is full ({MOST} at most).")
            if picture:
                photo = f"{uuid.uuid4().hex}.jpg"
                picture.save(self.folder / photo, quality=95, subsampling=0)
            new = {"id": id or uuid.uuid4().hex, **new, "photo": photo}
            first = not self.days
            self.state.update(days=[new if day["id"] == id else day for day in self.days] + ([] if old else [new]))
        if old and old["photo"] and old["photo"] != photo:
            (self.folder / old["photo"]).unlink(missing_ok=True)
        if first:
            self.engine.set_enabled(self.id, True)      # it should appear by itself
        self.redraw()
        self.changed()

    def routes(self, blueprint):
        def listing():
            today = datetime.date.today()
            return jsonify(longest=LONGEST, days=[{**day, "next": str(next_date(day, today) or ""),
                           "left": ((next_date(day, today) or today) - today).days} for day in self._sorted()])

        @blueprint.get("/days")
        def index():
            return listing()

        @blueprint.post("/days")
        def add():
            self._save(None)
            return listing()

        @blueprint.post("/days/<id>")
        def change(id):
            self._save(id)
            return listing()

        @blueprint.delete("/days/<id>")
        def delete(id):
            with self.lock:
                gone = [day for day in self.days if day["id"] == id]
                self.state.update(days=[day for day in self.days if day["id"] != id])
            for day in gone:
                if day["photo"]:
                    (self.folder / day["photo"]).unlink(missing_ok=True)
            self.redraw()
            self.changed()
            return listing()

        @blueprint.get("/photos/<name>")
        def photo(name):
            return send_from_directory(self.folder, name, max_age=31536000)


def length(line, letters):
    return sum(font.getlength(part) for part, font, _ in d.runs(line, letters, d.BOLD))


def check(values):
    """The part of a day that is typed, from a form."""
    words = " ".join(str(values.get("words", "")).split())
    if len(words) > LONGEST:
        raise ValueError(f"That is too long ({LONGEST} letters at most).")
    try:
        date = datetime.datetime.strptime(str(values.get("date")), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("Choose a date.") from None
    return {"date": str(date), "yearly": values.get("yearly") == "yes", "words": words}


def next_date(day, today):
    """Today or later, or None if it is over. 29 February is on the 28th in other years."""
    date = datetime.date.fromisoformat(day["date"])
    if not day["yearly"]:
        return date if date >= today else None
    for year in (today.year, today.year + 1):
        try:
            found = date.replace(year=year)
        except ValueError:
            found = datetime.date(year, 2, 28)
        if found >= today:
            return found

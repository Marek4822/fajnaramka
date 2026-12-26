"""A to-do list that everyone at home can change from their phone."""
import threading
import time
import uuid

from flask import jsonify, request

from eink import draw as d
from eink.fields import select, text
from eink.plugin import Plugin

MOST, LONGEST = 60, 120
SETTLE = 20         # seconds without a change before the display is updated, as a refresh takes half a minute
MARGIN = 14
LINE = 1.28
PAD, GAP = 0.32, 7     # above and below the words in letter sizes, and between the boxes


class Todo(Plugin):
    name = "To-do list"
    description = "Add things and tick them off on any phone."
    mode = "graphic"
    settings = [
        text("title", "Title", default="To do", max_length=40),
        select("done", "Finished things", [("show", "Crossed out, at the end"), ("hide", "Not shown")]),
    ]

    def setup(self):
        self.lock = threading.Lock()
        self.drawn = None       # the version on the display

    def render(self, size):
        self.drawn = self.state.get("changed", 0)
        return self.preview(size, {})

    def next_refresh(self, rendered):
        changed = self.state.get("changed", 0)
        return None if self.drawn == changed else changed + SETTLE

    def preview(self, size, values):
        things = self.things
        todo = [t for t in things if not t["done"]]
        done = [t for t in things if t["done"]] if self.options["done"] == "show" else []
        if not todo + done:
            return None
        title = d.readable(self.options["title"])
        self.caption = f"{title}: {len(todo)}" if title else str(len(todo))
        image, draw = d.canvas(size)
        width, height = size
        used = d.pill(draw, (width - MARGIN, 38), f"{len(todo)}", 24, 90, "rm", d.BLUE if todo else d.GREEN)
        x = MARGIN + 4
        for part, font, emoji in d.runs(title, 40, d.BOLD):
            if x + font.getlength(part) < width - MARGIN - used - 70:
                draw.text((x, 38), part, d.BLACK, font, anchor="lm")
            x += font.getlength(part)

        top, gap = 74, 12
        entries, tall = todo + done, height - 74 - 14
        letters, columns = self._largest(entries, width, tall, gap)
        room = (width - 2 * MARGIN - gap * (len(columns) - 1)) / len(columns)
        for i, column in enumerate(columns):
            y = top
            for entry, rows in column:
                x, bottom = MARGIN + i * (room + gap), y + (len(rows) * LINE + 2 * PAD) * letters
                d.row(draw, (round(x), round(y), round(x + room), round(bottom)))
                self._entry(draw, x + 12, y + PAD * letters, letters, entry, rows)
                y = bottom + GAP
        left = len(entries) - sum(map(len, columns))
        if left:
            d.text(draw, (width - MARGIN - used - 12, 38), f"+{left}", 22, 80, "rm", d.BOLD, d.BLUE)
        return image

    @staticmethod
    def _largest(entries, width, tall, gap):
        """(letters, columns) with the largest letters that fit. A column is [(entry, rows), ...]."""
        for letters in range(38, 17, -2):
            for count in (1, 2) if width > 600 else (1,):
                room = (width - 2 * MARGIN - gap * (count - 1)) / count - letters * 1.4 - 26
                columns, used, rest = [[]], 0, 0
                for entry in entries:
                    rows = d.wrap_runs(d.readable(entry["text"]), letters, room)
                    need = (len(rows) * LINE + 2 * PAD) * letters
                    if used + need > tall and columns[-1]:
                        if len(columns) == count:
                            rest += 1
                            break
                        columns.append([])
                        used = 0
                    columns[-1].append((entry, rows))
                    used += need + GAP
                if not rest:
                    return letters, columns
        return letters, columns

    @staticmethod
    def _entry(draw, x, y, letters, entry, rows):
        box = round(letters * 0.9)
        x, first = round(x), y + letters * LINE / 2
        square = (x, round(first - box / 2), x + box, round(first + box / 2))
        draw.rounded_rectangle(square, box // 4, fill=d.GREEN if entry["done"] else None,
                               outline=d.GREEN if entry["done"] else d.BLACK, width=max(letters // 11, 2))
        if entry["done"]:
            points = [(x + box * a, square[1] + box * b) for a, b in ((0.24, 0.53), (0.43, 0.72), (0.77, 0.3))]
            draw.line(points, fill=d.WHITE, width=max(letters // 8, 2), joint="curve")
        for i, row in enumerate(rows):
            at, middle = x + letters * 1.4, first + i * letters * LINE
            start = at
            for part, font, _ in d.runs(row, letters):
                draw.text((at, middle), part, d.BLACK, font, anchor="lm")
                at += font.getlength(part)
            if entry["done"]:
                draw.line((start, middle + letters * 0.06, at, middle + letters * 0.06), fill=d.BLACK, width=max(letters // 14, 2))

    # --- website: one small change at a time, so that two phones do not undo each other ---

    @property
    def things(self):
        return self.state.get("things", [])     # [{"id", "text", "done"}]

    def _save(self, things):
        self.state.update(things=things, changed=time.time())
        self.changed()

    def routes(self, blueprint):
        def listing():
            return jsonify(things=self.things, longest=LONGEST)

        def body():
            data = request.get_json(silent=True)
            return data if isinstance(data, dict) else {}

        def words(value):
            value = " ".join(value.split()) if isinstance(value, str) else ""
            if not value:
                raise ValueError("Write something first.")
            if len(value) > LONGEST:
                raise ValueError(f"That is too long ({LONGEST} letters at most).")
            return value

        @blueprint.get("/things")
        def index():
            return listing()

        @blueprint.post("/things")
        def add():
            new = {"id": uuid.uuid4().hex[:12], "text": words(body().get("text")), "done": False}
            with self.lock:
                if len(self.things) >= MOST:
                    raise ValueError(f"The list is full ({MOST} at most). Clear the finished ones first.")
                self._save(self.things + [new])
            return listing()

        @blueprint.put("/things/<id>")
        def change(id):
            data, new = body(), {}
            if "text" in data:
                new["text"] = words(data["text"])
            if "done" in data:
                new["done"] = data["done"] is True
            with self.lock:
                self._save([{**t, **new} if t["id"] == id else t for t in self.things])
            return listing()

        @blueprint.delete("/things/<id>")
        def delete(id):
            with self.lock:
                self._save([t for t in self.things if t["id"] != id])
            return listing()

        @blueprint.post("/clear")
        def clear():
            with self.lock:
                self._save([t for t in self.things if not t["done"]])
            return listing()

"""A famous painting, print or poster every day.

works.txt is the collection: chosen by hand, because not every painting works with
six inks. Wikipedia has the pictures. All artists died long ago, so they are free to use.
"""
import datetime
import io
import logging
import random
import re
import time
from pathlib import Path

from PIL import Image, ImageOps

from eink import imaging, net
from eink.draw import BLACK, BLUE, BOLD, canvas, card, paragraph, pill, text
from eink.fields import select
from eink.plugin import Plugin, PluginError

log = logging.getLogger(__name__)
WIKI = "https://en.wikipedia.org/w/api.php"
RETRY_AFTER = 10 * 60
TRIES = 3           # if a picture is gone from Wikipedia, use the one of the next day
MARGIN = 14
SIDE, BELOW = 240, 76       # room for the label next to or under the picture
KEEP = 0.75                 # a "large" picture shows at least this much of the original
HEADING = {"en": "ART OF THE DAY", "pl": "DZIEŁO DNIA"}


class Art(Plugin):
    name = "Art of the day"
    description = "A famous painting, print or poster, a new one every day."
    mode = "graphic"
    settings = [
        select("look", "Show", [
            ("whole", "Only the picture, all of it"),
            ("fill", "Only the picture, fills the screen, edges are cut"),
            ("label", "Whole picture with title"),
            ("large", "Large picture with title, edges may be cut a little")]),
        select("language", "Language", [("en", "English"), ("pl", "Polski")]),
    ]

    def setup(self):
        self.file = self.data_dir / "picture.jpg"
        self.retry_at, self.failed, self.problem = 0, None, ""

    def render(self, size):
        language = self.options["language"]
        wanted = f"{datetime.date.today()} {language}"
        if self.state.get("for") != wanted or not self.file.exists():
            now = time.time()
            if self.failed != wanted or not self.retry_at - RETRY_AFTER <= now < self.retry_at:
                try:
                    self._find(datetime.date.today(), language)
                    self.state.update({"for": wanted})
                    self.failed = None
                except PluginError as error:
                    log.warning("no new picture: %s", error)
                    self.failed, self.problem, self.retry_at = wanted, str(error), now + RETRY_AFTER
            if not self.file.exists():      # otherwise the last one stays a bit longer
                raise PluginError(self.problem)
        title, artist, year = (self.state.get(key, "") for key in ("title", "artist", "year"))
        self.caption = f"{title}, {artist}, {year}"
        with Image.open(self.file) as picture:
            if self.options["look"] in ("whole", "fill"):
                return self.dither(imaging.fit(picture, size, "white" if self.options["look"] == "whole" else "fill"))
            return self._with_label(picture, size, title, artist, year, language)

    def _with_label(self, picture, size, title, artist, year, language):
        image, draw = canvas(size)
        large = self.options["look"] == "large"
        margin, keep = (0, KEEP) if large else (MARGIN, 1)
        shape = picture.width / picture.height
        side = largest(shape, size[0] - 2 * margin - MARGIN - SIDE, size[1] - 2 * margin, keep)
        below = largest(shape, size[0] - 2 * margin, size[1] - 2 * margin - BELOW, keep)
        beside = side[0] * side[1] > below[0] * below[1]        # wherever the picture gets larger
        width, height = side if beside else below
        # Cut more from the bottom than from the top, where the heads are.
        photo = self.dither(ImageOps.fit(picture.convert("RGB"), (width, height), Image.Resampling.LANCZOS, centering=(0.5, 0.2)))
        if beside:
            x, y = margin, (size[1] - height) // 2
            left, right = x + width + 22, size[0] - MARGIN
            pill(draw, (left, 30), HEADING[language], 15, right - left, "lm")
            paragraph(draw, (left, 60, right, size[1] - 126), title, 38, 18, BOLD)
            card(draw, (left, size[1] - 100, right, size[1] - 14))
            text(draw, (left + 16, size[1] - 72), artist, 20, right - left - 30, "lm", BOLD)
            text(draw, (left + 16, size[1] - 42), year, 18, right - left - 30, "lm", BOLD, BLUE)
        else:
            x, y = (size[0] - width) // 2, max((size[1] - BELOW - height) // 2, margin)
            middle, room = size[0] / 2, size[0] - 2 * MARGIN
            text(draw, (middle, y + height + 27), title, 25, room, "mm", BOLD)
            text(draw, (middle, y + height + 56), f"{artist}, {year}", 18, room, "mm")
        image.paste(photo, (x, y))
        draw.rectangle((x - 1, y - 1, x + width, y + height), outline=BLACK)
        return image

    def _find(self, day, language):
        for work in todays_works(day)[:TRIES]:
            found = look_up(work["article"])
            if not found:
                log.warning("no picture of %s", work["article"])
                continue
            address, polish = found
            try:
                picture, _ = imaging.open_upload(io.BytesIO(net.download(address)), 1280)
            except ValueError as error:
                log.warning("picture skipped: %s", error)
                continue
            picture.save(self.file, quality=93)
            title = polish if language == "pl" and polish else work["title"]
            self.state.update(title=title, artist=work["artist"], year=work["year"])
            return
        raise PluginError("Wikipedia does not have today's picture.")


def largest(shape, width, height, keep):
    """(width, height) of a picture that fills this room as well as it can.

    shape: its width / height. Of the longer side, at least the part `keep` stays visible."""
    if shape < width / height:
        return min(width, round(height * shape / keep)), height
    return width, min(height, round(width / shape / keep))


def collection():
    works = []
    for line in Path(__file__).with_name("works.txt").read_text("utf-8").splitlines():
        if line and not line.startswith("#"):
            article, artist, year, *title = line.split("|")
            works.append({"article": article, "artist": artist, "year": year, "title": title[0] if title else short(article)})
    return works


def todays_works(day):
    """All works, today's first. Each one is shown once before any comes again."""
    works = collection()
    rounds, place = divmod(day.toordinal(), len(works))
    random.Random(rounds).shuffle(works)
    return works[place:] + works[:place]


def short(title):
    """"Irises (painting)" is just "Irises"."""
    return re.sub(r"\s*\([^)]*\)$", "", title)


def look_up(article):
    """(address of the picture, Polish title or None), or None."""
    answer = net.get_json(WIKI, {
        "action": "query", "format": "json", "formatversion": 2, "redirects": 1, "titles": article,
        "prop": "pageimages|langlinks", "piprop": "thumbnail", "pithumbsize": 1280, "lllang": "pl"})
    page = (answer.get("query", {}).get("pages") or [{}])[0]
    if not page.get("thumbnail"):
        return None
    links = page.get("langlinks") or []
    return page["thumbnail"]["source"], short(links[0]["title"]) if links else None

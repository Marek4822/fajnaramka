"""One historical event of this date, with a picture, from Wikipedia."""
import datetime
import html
import io
import logging
import random
import re
import time

from PIL import Image, ImageDraw

from eink import imaging, net
from eink.draw import BLUE, BOLD, canvas, card, day_and_month, paragraph, pill, star, text
from eink.fields import select
from eink.plugin import Plugin, PluginError

log = logging.getLogger(__name__)
FEED = "https://en.wikipedia.org/api/rest_v1/feed/onthisday/selected/{:02}/{:02}"
WIKI = "https://{}.wikipedia.org/w/api.php"
RETRY_AFTER = 10 * 60
TRIES = 6       # events to look at for one with a good picture

# Not everyone wants a massacre on the wall, so these come last.
GRIM = re.compile(r"kill|murder|massacre|dead|death|died|bomb|crash|attack|terror|execut|injur|strangl|assassin|genocid"
                  r"|zabi|zabó|mord|zgin|śmier|katastrof|ofiar|zamach|egzekuc|rozstrzel|ludobój|pożar|zmarł", re.I)
PICTURED = re.compile(r"\s*\((?:[^()]*\s)?(?:pictured|shown|depicted)[^()]*\)")
TITLE = {"en": "ON THIS DAY", "pl": "TEGO DNIA"}


class OnThisDay(Plugin):
    name = "On this day"
    description = "Something that happened on this date in history, from Wikipedia."
    mode = "graphic"
    settings = [select("language", "Language", [("en", "English"), ("pl", "Polski, with more Polish history")])]

    def setup(self):
        self.file = self.data_dir / "picture.jpg"
        self.retry_at, self.failed, self.problem = 0, None, ""

    def render(self, size):
        today, language = datetime.date.today(), self.options["language"]
        wanted = f"{today} {language}"
        if self.state.get("for") != wanted or not self.file.exists():
            now = time.time()
            if self.failed != wanted or not self.retry_at - RETRY_AFTER <= now < self.retry_at:
                try:
                    self._find(today, language)
                    self.state.update({"for": wanted})
                    self.failed = None
                except PluginError as error:
                    log.warning("no event: %s", error)
                    self.failed, self.problem, self.retry_at = wanted, str(error), now + RETRY_AFTER
            if self.failed:
                raise PluginError(self.problem)
        year, words = self.state["year"], self.state["text"]
        self.caption = f"{year}: {words}"

        image, draw = canvas(size)
        wide = size[0] > size[1]
        frame = (14, 14, 394, 466) if wide else (14, 14, 466, 384)
        with Image.open(self.file) as picture:
            photo = self.dither(imaging.fit(picture, (frame[2] - frame[0], frame[3] - frame[1]), "fill"))
        mask = Image.new("1", photo.size)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, photo.width - 1, photo.height - 1), 18, fill=1)
        image.paste(photo, frame[:2], mask)

        x0, y0, x1, y1 = (410, 14, 786, 466) if wide else (14, 398, 466, 786)
        middle = (x0 + x1) / 2
        pill(draw, (middle, y0 + 16), f"{TITLE[language]}  ·  {day_and_month(today, language)}", 15, x1 - x0)
        text(draw, (middle, y0 + 78), str(year), 80, x1 - x0 - 80, "mm", BOLD)
        for x, y, r in ((-150, 56, 8), (-122, 98, 5), (134, 52, 5), (152, 92, 8)):
            star(draw, middle + x, y0 + y, r)
        card(draw, (x0, y0 + 128, x1, y1))
        paragraph(draw, (x0 + 18, y0 + 142, x1 - 16, y1 - 34), words, 26)
        text(draw, (x0 + 18, y1 - 18), "Wikipedia", 13, 200, "lm", BOLD, BLUE)
        return image

    def _find(self, today, language):
        events = polish_events(today) if language == "pl" else english_events(today)
        random.Random(str(today)).shuffle(events)       # another one next year
        events.sort(key=lambda event: (bool(GRIM.search(event[1])), event[3]))
        for year, words, pages, _ in events[:TRIES]:
            address = self._picture_address(language, pages)
            if not address:
                continue
            try:
                picture, _ = imaging.open_upload(io.BytesIO(net.download(address)), 1200)
            except (ValueError, net.NetError) as error:
                log.info("picture skipped: %s", error)
                continue
            if min(picture.size) < 200:
                continue
            picture.save(self.file, quality=93)
            self.state.update(year=year, text=words)
            return
        raise PluginError("Wikipedia has no event with a good picture for today.")

    @staticmethod
    def _picture_address(language, pages):
        """The main photo of the first linked article that has one."""
        if not pages:
            return None
        answer = net.get_json(WIKI.format(language), {
            "action": "query", "format": "json", "formatversion": 2, "redirects": 1, "titles": "|".join(pages[:8]),
            "prop": "pageimages", "piprop": "thumbnail|name", "pithumbsize": 960, "pilimit": 8})
        query = answer.get("query", {})
        renamed = {r["from"]: r["to"] for step in ("normalized", "redirects") for r in query.get(step, [])}
        found = {page["title"]: page for page in query.get("pages", [])}
        for title in pages:
            title = renamed.get(title, title)
            page = found.get(renamed.get(title, title), {})
            # SVG files are flags, maps and logos.
            if page.get("thumbnail") and re.search(r"\.(jpe?g|png|webp|tiff?)$", page.get("pageimage", ""), re.I):
                return page["thumbnail"]["source"]
        return None


# Both return [(year, text, titles of articles, 0 for the preferred ones and 1 for the others), ...]

def english_events(today):
    answer = net.get_json(FEED.format(today.month, today.day))
    events = []
    for item in answer.get("selected", []):
        source = item.get("text", "")
        words = PICTURED.sub("", source).strip()
        pages = [page["titles"]["normalized"] for page in item.get("pages", [])]
        shown = PICTURED.search(source)
        if shown:       # start with the article named in or just before "(pictured)"
            before = source[:shown.end()].lower()
            pages.sort(key=lambda title: -before.rfind(title.lower()))
        if words and item.get("year"):
            events.append((item["year"], words, pages, 0))
    return events


def polish_events(today):
    """Polish Wikipedia has no feed, so this reads its article about the date."""
    answer = net.get_json(WIKI.format("pl"), {
        "action": "parse", "format": "json", "formatversion": 2, "prop": "wikitext", "redirects": 1,
        "page": day_and_month(today, "pl")})
    source = answer.get("parse", {}).get("wikitext", "")
    events = []
    for heading, section in re.findall(r"^==\s*Wydarzenia([^=\n]*)==\s*$(.*?)(?=^==[^=]|\Z)", source, re.M | re.S):
        year = None
        for line in section.splitlines():
            start = re.match(r"\*\s*\[\[(\d{3,4})(?:\|[^\]]*)?\]\]\s*(?:[–-]\s*(.*)|:)?", line)
            if start:
                year, words = int(start[1]), start[2]
            else:
                words = line[2:] if line.startswith("**") else None
            if not words or not year:
                continue
            pages = [p.strip() for p in re.findall(r"\[\[([^\]|#:]+)(?:[|#][^\]]*)?\]\]", words)]
            pages = [p for p in pages if not re.fullmatch(r"\d+( \w+)?", p)]
            words = plain(words)
            if len(words) > 25:
                events.append((year, words, pages, int("Polsce" not in heading)))
    return events


def plain(words):
    """Wikipedia markup to readable text."""
    words = re.sub(r"<ref[^>]*/>|<ref.*?</ref>|<!--.*?-->|\{\{[^{}]*\}\}", "", words, flags=re.S)
    words = re.sub(r"\[\[(?:Plik|File|Grafika):[^\]]*\]\]", "", words)
    words = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", words)
    words = re.sub(r"\[https?://\S+\s*([^\]]*)\]", r"\1", words)
    words = html.unescape(re.sub(r"<[^>]+>", "", words)).replace("'''", "").replace("''", "")
    words = re.sub(r"\s+", " ", words).strip()
    return words[:1].upper() + words[1:]

"""NASA's Astronomy Picture of the Day. https://github.com/nasa/apod-api

The API is down now and then, sometimes for days. NASA's website has the same
data for the last weeks, without a key, so that is the second try.
"""
import datetime
import html
import io
import logging
import re
import time
import urllib.parse

from PIL import Image, ImageDraw

from eink import imaging, net
from eink.draw import BOLD
from eink.draw import font as draw_font
from eink.fields import select, toggle
from eink.plugin import Plugin, PluginError

log = logging.getLogger(__name__)
API = "https://api.nasa.gov/planetary/apod"
WEBSITE = "https://science.nasa.gov/wp-json/wp/v2/apod-basic"
CHECK_EVERY = 3 * 3600      # looks for a new picture this often
RETRY_AFTER = 20 * 60       # after a failure
MAX_SIDE = 1600
LOOK_BACK = 6               # some days have only a video; then use the last picture before it


class Apod(Plugin):
    name = "NASA picture"
    description = "NASA's Astronomy Picture of the Day, a new one every day."
    key = "nasa"
    key_url = "https://api.nasa.gov"
    key_required = False
    settings = [
        select("fit", "Pictures with another shape", [
            ("fill", "Crop to fill the screen"), ("blur", "Show whole, blurred edges"),
            ("black", "Show whole, black edges")]),
        toggle("title", "Show the title", default=True),
    ]

    def setup(self):
        self.file = self.data_dir / "picture.jpg"
        self.next_check = 0
        self.last_key = None
        self.problem = None

    def render(self, size):
        key = self.api_key() or "DEMO_KEY"
        now = time.time()
        if now >= self.next_check or self.next_check > now + CHECK_EVERY or key != self.last_key:
            self.last_key = key
            try:
                self._update(key)
                self.problem, self.next_check = None, now + CHECK_EVERY
            except PluginError as error:
                log.warning("no new picture: %s", error)
                self.problem, self.next_check = str(error), now + RETRY_AFTER
        if not self.file.exists():
            raise PluginError(self.problem or "No picture yet.")

        title = self.state.get("title", "")
        self.caption = f"{title} ({self.state.get('date', '')})"
        with Image.open(self.file) as picture:
            image = imaging.fit(picture, size, self.options["fit"])
        if self.options["title"] and title:
            self._write_title(image, title)
        return image

    def _update(self, key):
        """Get the newest picture, unless we already have it."""
        try:
            return self._from_api(key)
        except PluginError as error:
            problem = error
        log.info("trying NASA's website, because: %s", problem)
        try:
            items = net.get_json(WEBSITE)       # newest first
            for item in items[:LOOK_BACK] if isinstance(items, list) else []:
                if isinstance(item, dict) and self._use(item):
                    return
        except PluginError as error:
            log.info("the website failed as well: %s", error)
        raise problem

    def _from_api(self, key):
        day = datetime.datetime.now(datetime.timezone.utc).date()
        for back in range(LOOK_BACK):
            params = {"api_key": key}
            if back:
                params["date"] = str(day - datetime.timedelta(days=back))
            try:
                item = net.get_json(API, params)
            except net.NetError as error:
                if error.status == 403:
                    raise PluginError("NASA does not accept the key. Check the line nasa = in keys.txt.") from None
                if error.status == 429:
                    raise PluginError("NASA's request limit is used up for now. Your own free key has a higher one.") from None
                if error.status in (400, 404):
                    continue        # nothing published for this day (yet)
                raise
            if not isinstance(item, dict):
                raise PluginError("NASA sent an answer in an unknown format.")
            if not back:
                try:
                    day = datetime.date.fromisoformat(str(item.get("date")))
                except ValueError:
                    pass
            if self._use(item):
                return
        raise PluginError("NASA has no usable picture for the last days.")

    def _use(self, item):
        """Make this the current picture. False if it has none that works."""
        address = picture_address(item)
        if not address:
            return False
        if item.get("date") == self.state.get("date") and self.file.exists():
            return True
        picture = self._download(address)
        if picture is None:
            return False
        picture.save(self.file, quality=95, subsampling=0)
        self.state.update(date=item.get("date"), title=plain(item.get("title", "")))
        return True

    @staticmethod
    def _download(address):
        """The picture, or None if it is unreadable or too big for a small Pi."""
        small = smaller(address)
        if small:
            try:
                return imaging.open_upload(io.BytesIO(net.download(small)), MAX_SIDE)[0]
            except (PluginError, ValueError) as error:
                log.info("no small version, trying the original: %s", error)
        try:
            return imaging.open_upload(io.BytesIO(net.download(address)), MAX_SIDE)[0]
        except ValueError as error:
            log.warning("picture skipped: %s", error)
        except net.NetError as error:
            if error.status not in (404, 413):
                raise
            log.warning("picture skipped: %s", error)
        return None

    def _write_title(self, image, title):
        font = draw_font(20, BOLD)
        draw = ImageDraw.Draw(image)
        draw.fontmode = "1"
        width, height = image.size
        while title and draw.textlength(title, font) > width - 60:
            title = title[:-2].rstrip() + "…" if len(title) > 2 else ""
        end = 14 + draw.textlength(title, font) + 32
        draw.rounded_rectangle((14, height - 54, end, height - 14), 20, fill="white", outline="black", width=2)
        draw.text((30, height - 34), title, "black", font, anchor="lm")


def plain(text):
    return html.unescape(re.sub(r"<[^>]+>", "", str(text))).strip()


def picture_address(item):
    """Where the picture is, or None. Videos often come with a still picture."""
    for address in (item.get("hdurl"), item.get("thumbnail_url"), item.get("url")):
        address = str(address or "")
        if address.startswith("//"):
            address = "https:" + address
        # "url" is mostly the web page, and "hdurl" may be the video itself.
        if address.startswith("http") and re.search(r"\.(jpe?g|png|gif|webp)$", urllib.parse.urlsplit(address).path, re.I):
            return address
    return None


def smaller(address):
    """The same picture from NASA's shrinking server (originals can be huge), or None."""
    parts = urllib.parse.urlsplit(address)
    folder = "/content/dam/science/"
    if parts.hostname != "assets.science.nasa.gov" or not parts.path.startswith(folder):
        return None
    return urllib.parse.urlunsplit(parts._replace(
        path="/dynamicimage/assets/science/" + parts.path[len(folder):], query=f"w={MAX_SIDE}&h={MAX_SIDE}&fit=clip"))

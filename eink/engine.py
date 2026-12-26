"""Decides what is on the display and when it changes.

One worker thread owns the panel. The website only queues commands, so it stays
responsive while a refresh (20-30 s) is running, and two refreshes never overlap.
"""
import hashlib
import io
import logging
import threading
import time
from pathlib import Path

from PIL import Image

from . import fields, imaging
from .panel import HEIGHT, WIDTH, PanelError
from .plugin import PluginError
from .store import JsonStore, write_atomic

log = logging.getLogger(__name__)

MINUTE, HOUR = 60, 3600
RETRY_AFTER = 60            # after an error, or when no plugin had a picture
FULL_REFRESH_AGE = 24 * HOUR  # redraw even an unchanged picture this often
TEST_CARD = "_test"

_TIMES = [(3 * MINUTE, "3 minutes"), (5 * MINUTE, "5 minutes"), (10 * MINUTE, "10 minutes"),
          (15 * MINUTE, "15 minutes"), (30 * MINUTE, "30 minutes"), (HOUR, "1 hour"),
          (2 * HOUR, "2 hours"), (4 * HOUR, "4 hours"), (8 * HOUR, "8 hours"),
          (12 * HOUR, "12 hours"), (24 * HOUR, "24 hours")]

TIMING = [
    fields.select("rotate", "Change plugin every", _TIMES, HOUR,
                  help="How long one plugin stays before the next one takes over."),
    fields.select("refresh", "Refresh the plugin every", [(0, "Never")] + _TIMES, 15 * MINUTE,
                  help="How often the plugin on screen updates. The carousel moves to its next picture. The clock has its own setting."),
]
PICTURE = [
    fields.select("look", "Look", [("clear", "Clear, finest dots"), ("inks", "Made for e-ink, more solid colour"),
                                   ("exact", "Exact colours, darker"),
                                   ("samples", "Waveshare style, coarse dots")]),
    fields.slider("saturation", "Colour", 0, 2, 0.05, 1.25),
    fields.slider("contrast", "Contrast", 0.5, 1.6, 0.05, 1.1),
    fields.slider("brightness", "Brightness", 0.5, 1.6, 0.05, 1.0),
    fields.slider("sharpness", "Sharpness", 0, 2, 0.1, 0.6),
    fields.slider("clean", "Clean white and black", 0, 2, 0.25, 1,
                  help="Removes coloured dots from nearly white and nearly black areas. Too much loses soft detail."),
]
MOUNTING = [
    fields.select("rotation", "Which way is up", [
        (0, "Landscape"), (90, "Portrait"), (180, "Landscape, upside down"),
        (270, "Portrait, upside down")]),
]
HOURS = [
    fields.toggle("hours_on", "Only work at certain hours"),
    fields.hours("hours", "Works from - to", [[6, 22]],
                 help="Outside these hours the display is blank and asleep. For a night, use one that ends at 24:00 "
                      "and one that starts at 00:00."),
]
ALL_SETTINGS = TIMING + PICTURE + MOUNTING + HOURS

COMMANDS = {"next", "refresh", "redraw", "show", "test", "compare", "off", "on"}


class Engine:
    def __init__(self, driver, data_dir):
        self.driver = driver
        self.data_dir = Path(data_dir)
        self.config = JsonStore(self.data_dir / "config.json")
        # What is physically on the panel. Survives restarts, just like e-ink does.
        self.state = JsonStore(self.data_dir / "display" / "state.json")
        self.plugins = {}
        self.busy = None            # None, "rendering" or "refreshing"
        self.error = None           # last display problem
        self.plugin_errors = {}     # id -> last render problem
        self.nothing_to_show = False
        self.refresh_seconds = 25.0 # how long the last refresh took
        self._retry_at = 0
        self._queue = []
        self._cond = threading.Condition()
        self._stopping = False
        self._thread = threading.Thread(target=self._loop, name="display")

    # --- settings ---------------------------------------------------------

    @property
    def settings(self):
        return fields.with_defaults(ALL_SETTINGS, self.config.get("settings", {}))

    def save_settings(self, incoming):
        incoming = fields.clean(ALL_SETTINGS, incoming)
        before = self.settings
        self.config.update(settings={**before, **incoming})
        after = self.settings
        if self.state.get("power") != "off" and self.state.get("plugin") and not self.state.get("asleep"):
            if before["rotation"] != after["rotation"]:
                self.command("refresh")
            elif any(before[f["key"]] != after[f["key"]] for f in PICTURE) \
                    or (self.state.get("comparing") and "look" in incoming):
                self.command("redraw")
        self.wake()

    @property
    def playlist(self):
        """Enabled plugin ids, in the order they are shown."""
        saved = self.config.get("playlist")
        if saved is None:
            return [id for id, p in self.plugins.items() if p.enabled_by_default]
        return [id for id in saved if id in self.plugins]

    def set_playlist(self, ids):
        if not isinstance(ids, list) or any(id not in self.plugins for id in ids) or len(set(ids)) != len(ids):
            raise ValueError("Unknown plugin in the list")
        # Keep plugins that failed to load, so they return once they are fixed.
        missing = [id for id in self.config.get("playlist") or [] if id not in self.plugins]
        self.config.update(playlist=ids + missing)
        self.wake()

    @property
    def canvas_size(self):
        return (WIDTH, HEIGHT) if self.settings["rotation"] in (0, 180) else (HEIGHT, WIDTH)

    # --- called by the website ---------------------------------------------

    def start(self):
        self._thread.start()

    def stop(self):
        """Waits for a running refresh: cutting it off leaves a half-drawn panel."""
        with self._cond:
            self._stopping = True
            self._cond.notify_all()
        self._thread.join()

    def command(self, name, argument=None):
        if name not in COMMANDS:
            raise ValueError("Unknown command")
        is_off = self.state.get("power") == "off"
        with self._cond:
            if is_off and name != "on" and ("on", None) not in self._queue:
                raise ValueError("The display is off. Turn it on first.")
            if self.state.get("asleep") and name not in ("on", "off"):
                raise ValueError("The display is asleep now. You can change its hours in Settings.")
            if name == "show" and argument not in self.playlist:
                raise ValueError("Turn this plugin on first.")
            if name == "compare" and (self.state.get("source_mode") != "photo"
                                      or self.state.get("plugin") not in self.plugins):
                raise ValueError("Put a photo on the display first.")
            if (name, argument) not in self._queue:     # impatient clicking is fine
                self._queue.append((name, argument))
            self._cond.notify_all()

    def set_paused(self, paused):
        # Resuming starts a fresh countdown instead of jumping immediately.
        if not paused and self.state.get("paused"):
            now = time.time()
            self.state.update(paused=False, plugin_since=now, rendered_at=now)
        else:
            self.state.update(paused=paused)
        self.wake()

    def wake(self):
        with self._cond:
            self._retry_at = 0
            self._cond.notify_all()

    def status(self):
        state, settings, due = dict(self.state), self.settings, self._due()
        with self._cond:
            queued = [name for name, _ in self._queue]
        plugin = self.plugins.get(state.get("plugin"))
        upcoming = self._candidates()
        name = "Test card" if state.get("plugin") == TEST_CARD else plugin.name if plugin else None
        return {
            "power": state.get("power", "on"),
            "asleep": bool(state.get("asleep")),
            "clock": time.strftime("%H:%M"),
            "paused": bool(state.get("paused")),
            "busy": self.busy,
            "queued": queued,
            "error": self.error,
            "nothing_to_show": self.nothing_to_show,
            "plugin": state.get("plugin"),
            "plugin_name": name,
            "caption": "Four looks: Clear, Made for e-ink, Exact, Waveshare" if state.get("comparing") else state.get("caption", ""),
            "shown_at": state.get("shown_at"),
            "frame": state.get("frame"),
            "size": state.get("size", list(self.canvas_size)),
            "next_plugin": self.plugins[upcoming[0]].name if upcoming else None,
            "next_change": due and {"action": due[0], "at": due[1]},
            "started": state.get("rendered_at"),
            "timing": {f["key"]: settings[f["key"]] for f in TIMING},
            "now": time.time(),
        }

    def preview(self, tuning):
        """The current picture as it would look with other slider positions."""
        source, mode = self._load_source()
        return None if source is None else self._for_website(imaging.convert(source, mode, tuning), mode)

    def current_picture(self):
        """What the display shows, or None."""
        try:
            with Image.open(self.data_dir / "display" / "current.png") as image:
                return self._for_website(image, self.state.get("source_mode"))
        except OSError:
            return None

    @staticmethod
    def _for_website(picture, mode):
        return imaging.seen_from_afar(picture) if mode == "photo" else picture.convert("RGB")

    # --- scheduling ---------------------------------------------------------

    def _working_hours(self, now):
        """(working now?, timestamp of the next switch or None)"""
        settings = self.settings
        if not settings["hours_on"] or settings["hours"] == [[0, 24]]:
            return True, None
        today = time.localtime(now)

        def at(hour, day):
            return time.mktime((today.tm_year, today.tm_mon, today.tm_mday + day,
                                int(hour), round(hour % 1 * 60), 0, 0, 0, -1))
        spans = []
        for day in (-1, 0, 1, 2):
            for start, end in settings["hours"]:
                if spans and spans[-1][1] == at(start, day):    # goes on past midnight
                    spans[-1][1] = at(end, day)
                else:
                    spans.append([at(start, day), at(end, day)])
        start, end = next(span for span in spans if now < span[1])
        return (True, end) if now >= start else (False, start)

    def _due(self):
        """(command, timestamp) of the next automatic change, or None."""
        if self.state.get("power") == "off":
            return None
        working, switch = self._working_hours(time.time())
        if self.state.get("asleep"):
            return ("wake", self._retry_at) if working else ("wake", switch)
        if not working:
            return "sleep", self._retry_at
        due = self._due_picture()
        return ("sleep", switch) if switch and (not due or switch < due[1]) else due

    def _due_picture(self):
        state, playlist = self.state, self.playlist
        if state.get("paused") or not playlist:
            return None
        now, settings = time.time(), self.settings
        current = state.get("plugin")
        since, rendered = state.get("plugin_since", 0), state.get("rendered_at", 0)
        if current != TEST_CARD and current not in playlist:
            due = ("next", 0)
        elif max(since, rendered) > now + 5:    # clock went backwards (a Pi has no battery clock)
            due = ("refresh" if current in playlist else "next", 0)
        else:
            due = ("next", since + settings["rotate"])
            refresh = self._next_refresh(current, rendered, settings)
            if refresh and refresh < due[1]:
                due = ("refresh", refresh)
        return due[0], max(due[1], self._retry_at)

    def _next_refresh(self, current, rendered, settings):
        if current == TEST_CARD:
            return None
        try:
            own = self.plugins[current].next_refresh(rendered)
            if own is not None:
                return max(float(own), rendered + 60)       # a faulty plugin must not wear out the panel
        except Exception as error:
            log.error("plugin %s: next_refresh failed: %s", current, error)
        return rendered + settings["refresh"] if settings["refresh"] else None

    def _candidates(self):
        """Playlist starting after the current plugin and wrapping around to it."""
        playlist, current = self.playlist, self.state.get("last_plugin")
        if current in playlist:
            i = playlist.index(current) + 1
            return playlist[i:] + playlist[:i]
        return playlist

    def _loop(self):
        try:
            imaging.warm_up()
            if self.state.get("dirty") and self.state.get("power") != "off" \
                    and not self.state.get("asleep") and self._working_hours(time.time())[0]:
                # Power was lost in the middle of a refresh.
                self._queue.insert(0, ("redraw", None))
        except Exception:
            log.exception("start-up problem")
        while True:
            with self._cond:
                if self._stopping:
                    return
                if self._queue:
                    job = self._queue.pop(0)
                    self.busy = "rendering"
                else:
                    due = self._due()
                    wait = min(due[1] - time.time(), 60) if due else 60
                    if not due or wait > 0:
                        self._cond.wait(max(wait, 0.05))
                        continue
                    job = (due[0], None)
                    self.busy = "rendering"
            try:
                self._run(*job)
                self.error = None
            except PanelError as error:
                log.error("%s", error)
                self.error = str(error)
                self._retry_at = time.time() + RETRY_AFTER
            except Exception as error:
                log.exception("command %s failed", job[0])
                self.error = f"{type(error).__name__}: {error}"
                self._retry_at = time.time() + RETRY_AFTER
            finally:
                self.busy = None

    # --- doing the work (display thread only) --------------------------------

    def _run(self, name, argument):
        current = self.state.get("plugin")
        if name == "off":
            if not self.state.get("asleep"):
                self._blank()
            self.state.update(power="off", asleep=False, plugin=None, caption="")
        elif name == "sleep":
            self._blank()
            self.state.update(asleep=True)
        elif name == "wake":
            source, mode = self._load_source()
            if self.state.get("paused") and source is not None and source.size == self.canvas_size:
                self._present(source, mode, force=True)
            else:
                self._show_first([current] + self._candidates())
            self.state.update(asleep=False)
        elif name == "on":
            if self.state.get("power") == "off":
                if not self._working_hours(time.time())[0]:
                    self.state.update(power="on", asleep=True)      # already blank
                    return
                self.state.update(power="on")
                self._show_first([self.state.get("last_plugin")] + self._candidates())
        elif name == "show":
            self._show_first([argument])
        elif name == "next":
            self._show_first(self._candidates())
        elif name == "refresh":
            self._show_first([current] + self._candidates(), keep_turn=True)
        elif name == "redraw":
            source, mode = self._load_source()
            if source is None or source.size != self.canvas_size:
                self._run("refresh", None)
            else:
                self._present(source, mode, force=True)
        elif name == "compare":
            source, _ = self._load_source()
            if source is None:
                raise ValueError("Put a photo on the display first.")
            self._draw(imaging.compare_looks(source, self.tuning()), force=True, comparing=True)
            now = time.time()       # leave time to look at it
            self.state.update(plugin_since=now, rendered_at=now)
        elif name == "test":
            self._present(imaging.colour_bars(self.canvas_size), "graphic", force=True)
            now = time.time()
            self.state.update(plugin=TEST_CARD, caption="", plugin_since=now, rendered_at=now)

    def _show_first(self, ids, keep_turn=False):
        """Show the first plugin in `ids` that has a picture."""
        previous = self.state.get("plugin")
        for id in dict.fromkeys(ids):
            plugin = self.plugins.get(id)
            if plugin is None or id not in self.playlist:
                continue
            image = self._render(plugin)
            if image is None:
                continue
            self._present(image, plugin.mode)
            now = time.time()
            changes = dict(plugin=id, last_plugin=id, caption=str(plugin.caption or ""), rendered_at=now)
            if not (keep_turn and id == previous):
                changes["plugin_since"] = now
            self.state.update(changes)
            self.nothing_to_show = False
            return
        self.nothing_to_show = True
        self._retry_at = time.time() + RETRY_AFTER

    def _render(self, plugin):
        size = self.canvas_size
        try:
            image = plugin.render(size)
            if image is not None and image.size != size:
                raise ValueError(f"render() returned {image.size}, expected {size}")
            self.plugin_errors.pop(plugin.id, None)
            return image
        except PluginError as error:
            log.warning("plugin %s: %s", plugin.id, error)
            self.plugin_errors[plugin.id] = str(error)
            return None
        except Exception as error:
            log.exception("plugin %s failed", plugin.id)
            self.plugin_errors[plugin.id] = f"{type(error).__name__}: {error}"
            return None

    def _present(self, image, mode, force=False):
        picture = imaging.convert(image, mode, self.tuning())
        self._draw(picture, force, source=image, source_mode=mode)

    def tuning(self):
        """The user's picture settings, for imaging.convert()."""
        settings = self.settings
        return {f["key"]: settings[f["key"]] for f in PICTURE}

    def _draw(self, picture, force, source=None, comparing=False, **changes):
        rotation = self.settings["rotation"]
        turned = {0: None, 90: Image.Transpose.ROTATE_90, 180: Image.Transpose.ROTATE_180,
                  270: Image.Transpose.ROTATE_270}[rotation]
        packed = imaging.pack(picture if turned is None else picture.transpose(turned))
        digest = hashlib.sha1(packed).hexdigest()[:16]

        fresh = time.time() - self.state.get("shown_at", 0) < FULL_REFRESH_AGE
        if digest == self.state.get("digest") and fresh and not force and not self.state.get("dirty"):
            return      # the very same picture is already there; spare the panel

        if source is not None:
            self._save_png("source.png", source.convert("RGB"))
        self._to_panel(lambda: self.driver.show(packed), picture, digest=digest, comparing=comparing, **changes)

    def _blank(self):
        # Blank first: e-ink keeps its last picture even without power.
        blank = Image.new("RGB", self.canvas_size, "white")
        self._to_panel(self.driver.clear, imaging.convert(blank, "graphic"), digest="blank", comparing=False)

    def _to_panel(self, draw, picture, **changes):
        """Draw, and only then record it as what the display shows."""
        self.state.update(dirty=True)
        self.busy = "refreshing"
        started = time.monotonic()
        draw()
        self.refresh_seconds = time.monotonic() - started
        log.info("display refreshed in %.1f s", self.refresh_seconds)
        self._save_png("current.png", picture)
        now = time.time()
        self.state.update(dirty=False, shown_at=now, frame=str(int(now * 1000)),
                          size=list(picture.size), **changes)

    # --- files ----------------------------------------------------------------

    def _save_png(self, name, image):
        buffer = io.BytesIO()
        image.save(buffer, "PNG", compress_level=3)
        write_atomic(self.data_dir / "display" / name, buffer.getvalue())

    def _load_source(self):
        try:
            with Image.open(self.data_dir / "display" / "source.png") as image:
                return image.convert("RGB"), self.state.get("source_mode", "photo")
        except (OSError, ValueError):
            return None, None

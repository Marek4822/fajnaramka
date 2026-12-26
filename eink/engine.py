"""Decides what is on the display and when it changes.

One worker thread owns the panel. The website only queues commands, so it stays
responsive while a refresh (20-30 s) is running, and two refreshes never overlap.
"""
import hashlib
import io
import itertools
import logging
import re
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
    fields.select("rotate", "Change every", _TIMES, HOUR,
                  help="How long a photo or plugin stays. You can give each its own time on the Carousel page."),
    fields.select("refresh", "Update plugins every", [(0, "Never")] + _TIMES, 15 * MINUTE,
                  help="How often a plugin gets new information while it is on display. The clock has its own setting."),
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
    fields.hours("hours", "Works from - to", [[6, 22]], only_if="hours_on", days="hours_by_day",
                 help="Type a time or drag. Pick a day to give it its own hours; a dot marks those. "
                      "Outside these hours the display is blank and asleep."),
    fields.days("hours_by_day", "Hours of single days"),
    fields.toggle("clean", "Clean the screen every night", default=True,
                  help="Turns the whole screen black and then white, so old pictures leave no shadow. Happens once a day "
                       "before the display goes to sleep, or at 3:00 if it has no working hours."),
]
ALL_SETTINGS = TIMING + PICTURE + MOUNTING + HOURS

COMMANDS = {"next", "refresh", "redraw", "show", "test", "compare", "off", "on", "clean"}


MOST_ITEMS = 1000
CLEAN_AT = 3                # o'clock, for a display that never sleeps


def item_of(id):
    """"clock#2", the second clock in the carousel, is the item "clock"."""
    return id.partition("#")[0]


def plugin_of(id):
    return item_of(id).partition("/")[0]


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
        self._carousel_lock = threading.Lock()
        self._render_lock = threading.Lock()    # plugins need not expect two renders at once
        self._preview_lock = threading.Lock()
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
        if self.state.get("power") != "off" and self.state.get("item") and not self.state.get("asleep"):
            if before["rotation"] != after["rotation"]:
                self.command("refresh")
            elif any(before[f["key"]] != after[f["key"]] for f in PICTURE) \
                    or (self.state.get("comparing") and "look" in incoming):
                self.command("redraw")
        self.wake()

    # --- the carousel -------------------------------------------------------
    #
    # A list of items that take turns. An item is a plugin ("clock") or one thing
    # inside a plugin ("carousel/<photo>"). Saved as {"on": [...], "off": [...]} with
    # entries like {"id": "clock", "time": 0}; "off" remembers order and times.
    # The same item can be in the list more than once: "clock", "clock#2", "clock#3".

    def known_items(self):
        """{item id: {"plugin", "name", "image"}} of everything that could be shown."""
        known = {}
        for id, plugin in self.plugins.items():
            try:
                inside = plugin.items()
            except Exception:
                log.exception("plugin %s: items failed", id)
                continue
            if inside is None:
                known[id] = {"plugin": id, "name": plugin.name, "image": None}
            else:
                known.update({f"{id}/{i['id']}": {"plugin": id, "name": i["name"], "image": i.get("image"),
                                              "edit": i.get("edit")} for i in inside})
        return known

    def _entries(self, which):
        return list(self.config.get("carousel", {}).get(which, []))

    @property
    def playlist(self):
        """Ids of the items in the carousel, in the order they are shown."""
        known = self.known_items()
        return [entry["id"] for entry in self._entries("on") if item_of(entry["id"]) in known]

    @property
    def active_plugins(self):
        """Ids of the plugins with something in the carousel, in order."""
        return list(dict.fromkeys(plugin_of(id) for id in self.playlist))

    def _wish(self, id):
        try:
            return self._plugin(id).wish()
        except Exception as error:
            log.error("plugin %s: wish failed: %s", id, error)
            return "normal"

    @property
    def today_only(self):
        """The items that want this day for themselves."""
        return [id for id in self.playlist if self._wish(id) == "only"]

    def _day_changed(self):
        """Has a day with something special just begun or ended?"""
        return self.today_only != self.state.get("today_only", [])

    def carousel(self):
        """(items in the carousel, items left out), for the website."""
        known, on = self.known_items(), self._entries("on")
        off = self._entries("off")
        listed = {item_of(entry["id"]) for entry in on + off}
        off += [{"id": id, "time": 0} for id in known if id not in listed]
        return tuple([{**entry, "item": item_of(entry["id"]), **known[item_of(entry["id"])]}
                      for entry in part if item_of(entry["id"]) in known] for part in (on, off))

    def set_carousel(self, items):
        """items: [{"id", "time"}]. An id that is there again becomes a new copy."""
        times = {0} | {seconds for seconds, _ in _TIMES}
        known = self.known_items()
        if not isinstance(items, list) or not all(
                isinstance(i, dict) and isinstance(i.get("id"), str)
                and re.fullmatch(r"[^#]+(#[1-9]\d{0,3})?", i["id"]) and item_of(i["id"]) in known
                and type(i.get("time", 0)) is int and i.get("time", 0) in times for i in items):
            raise ValueError("The carousel has changed meanwhile. Reload the page and try again.")
        if len(items) > MOST_ITEMS:
            raise ValueError(f"The carousel is full ({MOST_ITEMS} at most).")
        taken, entries = {i["id"] for i in items}, {}
        for i in items:
            id = i["id"]
            if id in entries:
                item = item_of(id)
                id = next(new for n in itertools.count(2) if (new := f"{item}#{n}") not in taken)
                taken.add(id)
            entries[id] = {"id": id, "time": i.get("time", 0)}
        with self._carousel_lock:
            self._save_carousel(list(entries.values()))

    def set_enabled(self, plugin_id, enabled):
        """Put everything of a plugin into the carousel, or take it out."""
        with self._carousel_lock:
            on, off = self.carousel()
            keep = [i for i in on if i["plugin"] != plugin_id]
            if enabled:
                keep = on + [i for i in off if i["plugin"] == plugin_id]
                if not any(i["plugin"] == plugin_id for i in keep):
                    raise ValueError("There is nothing in it yet. Add something first.")
            self._save_carousel([{"id": i["id"], "time": i["time"]} for i in keep])

    def add_item(self, plugin_id, item):
        """A new thing inside a plugin goes behind the others of that plugin."""
        with self._carousel_lock:
            on = self._entries("on")
            places = [i for i, entry in enumerate(on) if entry["id"].startswith(plugin_id + "/")]
            on.insert(places[-1] + 1 if places else len(on), {"id": f"{plugin_id}/{item}", "time": 0})
            self._save_carousel(on)

    def _save_carousel(self, on):
        known, before = self.known_items(), self._entries("on")
        # Keep plugins that failed to load, so they return once they are fixed.
        lost = lambda entry: plugin_of(entry["id"]) not in self.plugins
        chosen = {entry["id"] for entry in on}
        on = on + [entry for entry in before if lost(entry) and entry["id"] not in chosen]
        chosen = {entry["id"] for entry in on}
        items = {item_of(id) for id in chosen}      # one copy left is enough to not be "off"
        off = [entry for entry in before + self._entries("off")
               if item_of(entry["id"]) not in items and (lost(entry) or item_of(entry["id"]) in known)]
        self.config.update(carousel={"on": on, "off": off})

        # When the item on display is taken out, go on from its place, not from the start.
        order, last = [entry["id"] for entry in before], self.state.get("last_item")
        if last in order and last not in chosen:
            self.state.update(last_item=next((id for id in reversed(order[:order.index(last)]) if id in chosen), None))
        self.wake()

    def _upgrade(self):
        """Older versions had a list of plugins, and the photos took turns inside theirs."""
        if "carousel" in self.config:
            return
        ids = self.config.get("playlist")
        if ids is None:
            ids = [id for id, plugin in self.plugins.items() if plugin.enabled_by_default]
        known = self.known_items()
        on = [item for id in ids for item in ([i for i in known if known[i]["plugin"] == id] if id in self.plugins else [id])]
        self.config.update(carousel={"on": [{"id": id, "time": 0} for id in on], "off": []})
        current = self.state.get("plugin")
        if current in self.plugins and current not in known:
            current = f"{current}/{self.plugins[current].state.get('last')}"
        self.state.update(item=current, last_item=current)

    @property
    def canvas_size(self):
        return (WIDTH, HEIGHT) if self.settings["rotation"] in (0, 180) else (HEIGHT, WIDTH)

    # --- called by the website ---------------------------------------------

    def start(self):
        self._upgrade()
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
            if name == "show" and not self._matching(argument):
                raise ValueError("Add it to the carousel first.")
            if name == "show" and all(self._wish(id) == "skip" for id in self._matching(argument)):
                raise ValueError("Today is not its day. Look at the preview instead.")
            if name == "clean" and not self.state.get("item"):
                raise ValueError("There is nothing on the display yet.")
            if name == "compare" and (self.state.get("source_mode") != "photo"
                                      or self._plugin(self.state.get("item")) is None):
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
        item = state.get("item")
        plugin = self._plugin(item)
        upcoming = self._candidates()
        name = "Test card" if item == TEST_CARD else plugin.name if plugin else None
        return {
            "power": state.get("power", "on"),
            "asleep": bool(state.get("asleep")),
            "clock": time.strftime("%H:%M"),
            "paused": bool(state.get("paused")),
            "busy": self.busy,
            "queued": queued,
            "error": self.error,
            "nothing_to_show": self.nothing_to_show,
            "today_only": bool(self.today_only),
            "item": item,
            "plugin": plugin.id if plugin else None,
            "plugin_name": name,
            "caption": "Four looks: Clear, Made for e-ink, Exact, Waveshare" if state.get("comparing") else state.get("caption", ""),
            "shown_at": state.get("shown_at"),
            "frame": state.get("frame"),
            "size": state.get("size", list(self.canvas_size)),
            "next_item": upcoming[0] if upcoming else None,
            "next_name": self.known_items().get(item_of(upcoming[0]), {}).get("name") if upcoming else None,
            "next_change": due and {"action": due[0], "at": due[1]},
            "started": state.get("rendered_at"),
            "timing": {f["key"]: settings[f["key"]] for f in TIMING},
            "now": time.time(),
        }

    def preview(self, tuning):
        """The current picture as it would look with other slider positions."""
        source, mode = self._load_source()
        return None if source is None else self._for_website(imaging.convert(source, mode, tuning), mode)

    def preview_item(self, id, values):
        """What an item would look like on the display, without touching the display."""
        plugin, inside = self._plugin(id), item_of(id).partition("/")[2]
        if plugin is None or (item_of(id) not in self.known_items()):
            raise ValueError("There is nothing to preview.")
        # One at a time. Waiting for long would use up the threads of the website.
        if not self._preview_lock.acquire(timeout=10):
            raise ValueError("Another preview is still being drawn. Try again in a moment.")
        try:
            with self._render_lock:
                caption = plugin.caption
                try:
                    size = self.canvas_size
                    image = plugin.render_item(inside, size) if inside else plugin.preview(size, values)
                finally:
                    plugin.caption = caption
            if image is None:
                raise ValueError("There is nothing to show yet.")
            return self._for_website(imaging.convert(image, plugin.mode, self.tuning()), plugin.mode)
        except (PluginError, ValueError) as error:
            raise ValueError(str(error))
        except Exception as error:
            log.exception("preview of %s failed", id)
            raise ValueError(f"{type(error).__name__}: {error}")
        finally:
            self._preview_lock.release()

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
        week = [fields.hours_of_day(day, settings["hours_by_day"], settings["hours"]) for day in range(7)]
        if not settings["hours_on"] or all(ranges == [[0, 24]] for ranges in week):
            return True, None
        today = time.localtime(now)

        def at(hour, day):
            return time.mktime((today.tm_year, today.tm_mon, today.tm_mday + day,
                                int(hour), round(hour % 1 * 60), 0, 0, 0, -1))
        spans = []
        for day in range(-1, 9):        # the next working day can be a week away
            for start, end in week[(today.tm_wday + day) % 7]:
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
        due = [self._due_picture(), switch and ("sleep", switch), None if switch else self._due_cleaning()]
        return min(filter(None, due), key=lambda job: job[1], default=None)

    def _due_cleaning(self):
        """For a display that never sleeps: at night, or within the hour after that."""
        if not self.settings["clean"] or not self.state.get("item"):
            return None
        now = time.time()
        today = time.localtime(now)
        at = lambda day: time.mktime((today.tm_year, today.tm_mon, today.tm_mday + day, CLEAN_AT, 0, 0, 0, 0, -1))
        if at(0) <= now < at(0) + HOUR and self.state.get("cleaned_at", 0) < at(0):
            return "clean", max(at(0), self._retry_at)
        return "clean", at(0) if now < at(0) else at(1)

    def _due_picture(self):
        state, playlist = self.state, self.playlist
        if state.get("paused") or not playlist:
            return None
        now, settings = time.time(), self.settings
        current = state.get("item")
        since, rendered = state.get("plugin_since", 0), state.get("rendered_at", 0)
        if all(self._wish(id) == "skip" for id in playlist):
            return None
        if self._day_changed() or (current != TEST_CARD and (current not in playlist or self._wish(current) == "skip")):
            due = ("next", 0)
        elif max(since, rendered) > now + 5:    # clock went backwards (a Pi has no battery clock)
            due = ("refresh" if current in playlist else "next", 0)
        else:
            due = ("next", since + self._turn(current, settings))
            refresh = self._next_refresh(current, rendered, settings)
            if refresh and refresh < due[1]:
                due = ("refresh", refresh)
        return due[0], max(due[1], self._retry_at)

    def _turn(self, item, settings):
        """How long this item stays, in seconds."""
        own = next((entry["time"] for entry in self._entries("on") if entry["id"] == item), 0)
        return own or settings["rotate"]

    def _plugin(self, item):
        return self.plugins.get(plugin_of(item)) if item else None

    def _matching(self, id):
        """This place in the carousel, or else the places with this item or plugin, next one first."""
        places = self._from_current(self.playlist)
        return [id] if id in places else [place for place in places if id in (item_of(place), plugin_of(place))]

    def _next_refresh(self, current, rendered, settings):
        if current == TEST_CARD:
            return None
        try:
            own = self._plugin(current).next_refresh(rendered)
            if own is not None:
                return max(float(own), rendered + 60)       # a faulty plugin must not wear out the panel
        except Exception as error:
            log.error("plugin %s: next_refresh failed: %s", current, error)
        return rendered + settings["refresh"] if settings["refresh"] else None

    def _candidates(self):
        """What can be shown next, best one first."""
        playlist = [id for id in self._from_current(self.playlist) if self._wish(id) != "skip"]
        only = self.today_only
        # The others only in case the special ones have no picture.
        return sorted(playlist, key=lambda id: id not in only) if only else playlist

    def _from_current(self, playlist):
        """The items starting after the current one and wrapping around to it."""
        current = self.state.get("last_item")
        if current in playlist:
            i = playlist.index(current) + 1
            return playlist[i:] + playlist[:i]
        return playlist

    def _first(self, id):
        """This one if possible, or else the next. Not on the morning of a special day."""
        return ([] if self._day_changed() else [id]) + self._candidates()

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
        current = self.state.get("item")
        if name == "off":
            if not self.state.get("asleep"):
                self._blank()
            self.state.update(power="off", asleep=False, item=None, caption="")
        elif name == "sleep":
            if self.settings["clean"] and current and time.time() - self.state.get("cleaned_at", 0) > 20 * HOUR:
                self._black()
                self.state.update(cleaned_at=time.time())
            self._blank()
            self.state.update(asleep=True)
        elif name == "wake":
            source, mode = self._load_source()
            if self.state.get("paused") and source is not None and source.size == self.canvas_size:
                self._present(source, mode, force=True)
            else:
                self._show_first(self._first(current))
            self.state.update(asleep=False)
        elif name == "on":
            if self.state.get("power") == "off":
                if not self._working_hours(time.time())[0]:
                    self.state.update(power="on", asleep=True)      # already blank
                    return
                self.state.update(power="on")
                self._show_first(self._first(self.state.get("last_item")))
        elif name == "show":
            self._show_first(self._matching(argument))
        elif name == "next":
            self._show_first(self._candidates())
        elif name == "refresh":
            self._show_first(self._first(current), keep_turn=True)
        elif name == "redraw":
            source, mode = self._load_source()
            if source is None or source.size != self.canvas_size:
                self._run("refresh", None)
            else:
                self._present(source, mode, force=True)
        elif name == "clean":
            self._black()
            self._blank()
            self._run("redraw", None)
            self.state.update(cleaned_at=time.time())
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
            self.state.update(item=TEST_CARD, caption="", plugin_since=now, rendered_at=now)

    def _show_first(self, ids, keep_turn=False):
        """Show the first item in `ids` that has a picture."""
        previous, today_only = self.state.get("item"), self.today_only
        for id in dict.fromkeys(ids):
            plugin = self._plugin(id)
            if plugin is None or id not in self.playlist:
                continue
            image, caption = self._render(plugin, item_of(id).partition("/")[2])
            if image is None:
                continue
            self._present(image, plugin.mode)
            now = time.time()
            changes = dict(item=id, last_item=id, caption=caption, rendered_at=now, today_only=today_only)
            if not (keep_turn and id == previous):
                changes["plugin_since"] = now
            self.state.update(changes)
            self.nothing_to_show = False
            return
        self.nothing_to_show = True
        self._retry_at = time.time() + RETRY_AFTER

    def _render(self, plugin, inside):
        size = self.canvas_size
        try:
            with self._render_lock:
                image = plugin.render_item(inside, size) if inside else plugin.render(size)
                caption = str(plugin.caption or "")
            if image is not None and image.size != size:
                raise ValueError(f"render() returned {image.size}, expected {size}")
            self.plugin_errors.pop(plugin.id, None)
            return image, caption
        except PluginError as error:
            log.warning("plugin %s: %s", plugin.id, error)
            self.plugin_errors[plugin.id] = str(error)
            return None, ""
        except Exception as error:
            log.exception("plugin %s failed", plugin.id)
            self.plugin_errors[plugin.id] = f"{type(error).__name__}: {error}"
            return None, ""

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

    def _black(self):
        """With white after it, this moves all the ink once, which takes away the shadow of old pictures."""
        black = imaging.convert(Image.new("RGB", self.canvas_size, "black"), "graphic")
        self._to_panel(lambda: self.driver.show(imaging.pack(black if black.width == WIDTH else black.transpose(
            Image.Transpose.ROTATE_90))), black, digest="black", comparing=False)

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

"""Base class for plugins, and the loader that finds them.

A plugin is a folder in plugins/ whose __init__.py has a Plugin subclass:

    from PIL import Image
    from eink.plugin import Plugin

    class Hello(Plugin):
        name = "Hello"
        def render(self, size):
            return Image.new("RGB", size, "red")

That is all it takes; it shows up on the website after a restart.
See README.md for the optional parts.
"""
import importlib
import logging
import re
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

from . import fields, imaging, keys
from .store import JsonStore

log = logging.getLogger(__name__)
PLUGIN_DIR = Path(__file__).resolve().parent.parent / "plugins"


class PluginError(Exception):
    """A problem to show to the user as it is, such as "This place was not found."."""


class Plugin:
    name = "Unnamed plugin"
    description = ""
    mode = "photo"      # "photo" dithers, "graphic" keeps flat ink colours crisp
    settings = []       # see eink/fields.py; builds the form on the website
    enabled_by_default = False
    key = None          # name of a line in keys.txt, if the plugin needs an API key
    key_url = ""        # where to get one
    key_required = True

    # --- override these ---

    def setup(self):
        """Called once at start."""

    def render(self, size):
        """Return a PIL image of exactly `size`, or None if there is nothing to show.

        Runs in a background thread, so slow work such as a download is fine as
        long as it has a timeout. Called again every time the picture is due.
        """
        raise NotImplementedError

    def items(self):
        """For a plugin with several things to show, such as photos. Each one gets its own
        place in the carousel: [{"id": "a1", "name": "Beach", "image": "/address/of/thumbnail"}, ...]
        With "edit": "Crop", its menu has a button with that name, which calls edit(id, tools) in ui.js.
        Then render_item() is used instead of render(). None: the plugin is one thing."""
        return None

    def render_item(self, item, size):
        """Like render(), for the item with this id."""
        raise NotImplementedError

    def preview(self, size, values):
        """The picture for the plugin's page on the website. `values` (texts) is what ui.js
        gave to preview(), for something that is not saved yet."""
        return self.render(size)

    def next_refresh(self, rendered):
        """When to render again (a timestamp), given when it was last rendered.

        None: as often as the user chose under "Update plugins every". math.inf: never."""
        return None

    def wish(self):
        """For a plugin that depends on the date: "normal", "skip" (nothing to show today)
        or "only" (nothing else today). Asked often, so it has to be quick."""
        return "normal"

    def routes(self, blueprint):
        """Add Flask routes; they live under /api/plugins/<folder name>/."""

    # --- use these ---

    def api_key(self):
        """The key from keys.txt. Raises an explanation if a required one is missing."""
        value = keys.get(self.key)
        if not value and self.key_required:
            raise PluginError(self.key_note)
        return value

    @property
    def key_note(self):
        """What to tell the user about a missing key, or None."""
        if not self.key or keys.get(self.key):
            return None
        where = f"Get a free one at {self.key_url} and put it in keys.txt, on the line {self.key} ="
        return f"This plugin needs a key. {where}" if self.key_required else f"Works without a key, but not reliably. {where}"

    caption = ""        # set in render(); shown under the preview on the website

    @property
    def options(self):
        """Current values of `settings`, always valid."""
        return fields.with_defaults(self.settings, self._saved)

    def changed(self):
        """Tell the frame there is new content, in case it had nothing to show."""
        self.engine.wake()

    def added(self, item):
        """Tell the frame that items() has a new one, so it goes into the carousel."""
        self.engine.add_item(self.id, item)

    def redraw(self, item=None):
        """Render again if this plugin, or this one of its items, is on the display."""
        current = self.engine.state.get("item") or ""
        if current.partition("#")[0] == (f"{self.id}/{item}" if item else self.id):
            try:
                self.engine.command("refresh")
            except ValueError:
                pass            # off or asleep; it is rendered again afterwards anyway

    def show_now(self, item=None):
        """Put this plugin, or one of its items, on the display right away."""
        self.engine.command("show", f"{self.id}/{item}" if item else self.id)

    def dither(self, image):
        """A photo turned into dots of the six inks, with the user's picture settings.
        For photos inside a "graphic" plugin."""
        return imaging.in_pure_colours(imaging.convert(image, "photo", self.engine.tuning()))

    @staticmethod
    def font(size, bold=False):
        return _font(size, bold)

    # --- filled in by the loader ---

    def _attach(self, id, engine, data_dir):
        self.id = id
        self.engine = engine
        self.data_dir = data_dir            # a private folder for files
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._saved = JsonStore(data_dir / "settings.json")
        self.state = JsonStore(data_dir / "state.json")     # free for the plugin to use

    def save_options(self, incoming):
        self._saved.update(fields.clean(self.settings, incoming))


@lru_cache(maxsize=32)
def _font(size, bold):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    return ImageFont.truetype(name, size)


def load_plugins(engine, data_dir):
    """Returns (plugins, errors). One broken plugin never takes the others down."""
    plugins, errors = {}, {}
    for folder in sorted(PLUGIN_DIR.iterdir()):
        if not (folder / "__init__.py").exists():
            continue
        id = folder.name
        try:
            if not re.fullmatch(r"[a-z][a-z0-9_]*", id):
                raise ValueError("folder name may only use a-z, 0-9 and _")
            module = importlib.import_module(f"plugins.{id}")
            classes = [c for c in vars(module).values() if isinstance(c, type)
                       and issubclass(c, Plugin) and c.__module__ == module.__name__]
            if len(classes) != 1:
                raise ValueError(f"expected one Plugin class in __init__.py, found {len(classes)}")
            plugin = classes[0]()
            plugin._attach(id, engine, Path(data_dir) / "plugins" / id)
            plugin.setup()
            plugins[id] = plugin
        except Exception as error:
            log.exception("plugin %s could not be loaded", id)
            errors[id] = f"{type(error).__name__}: {error}"
    return plugins, errors

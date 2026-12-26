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

from . import fields
from .store import JsonStore

log = logging.getLogger(__name__)
PLUGIN_DIR = Path(__file__).resolve().parent.parent / "plugins"


class Plugin:
    name = "Unnamed plugin"
    description = ""
    mode = "photo"      # "photo" dithers, "graphic" keeps flat ink colours crisp
    settings = []       # see eink/fields.py; builds the form on the website
    enabled_by_default = False

    # --- override these ---

    def setup(self):
        """Called once at start."""

    def render(self, size):
        """Return a PIL image of exactly `size`, or None if there is nothing to show.

        Runs in a background thread, so slow work such as a download is fine as
        long as it has a timeout. Called again every time the picture is due.
        """
        raise NotImplementedError

    def routes(self, blueprint):
        """Add Flask routes; they live under /api/plugins/<folder name>/."""

    # --- use these ---

    caption = ""        # set in render(); shown under the preview on the website

    @property
    def options(self):
        """Current values of `settings`, always valid."""
        return fields.with_defaults(self.settings, self._saved)

    def changed(self):
        """Tell the frame there is new content, in case it had nothing to show."""
        self.engine.wake()

    def show_now(self):
        """Put this plugin on the display right away."""
        self.engine.command("show", self.id)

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

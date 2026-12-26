"""API keys live in keys.txt, one per line:  name = key

The file is made on first start, with a line for every plugin that wants a key.
Git ignores it, so keys never end up online. It is read each time a key is
needed: save the file and it works, no restart.
"""
import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)
FILE = Path(__file__).resolve().parent.parent / "keys.txt"
INTRO = "# Put your key after the = sign and save. That is all, no restart needed.\n"


def _read():
    found = {}
    try:
        lines = FILE.read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return found
    for line in lines:
        name, equals, value = line.partition("=")
        if equals and not name.lstrip().startswith("#"):
            found[name.strip().lower()] = value.strip().strip("\"'")
    return found


def get(name):
    """The key, or "" if it is not filled in."""
    return _read().get(name, "")


def prepare(plugins):
    """Create the file, or add lines for plugins that are new."""
    try:
        have, text = _read(), "" if FILE.exists() else INTRO
        for plugin in plugins:
            if plugin.key and plugin.key not in have:
                text += f"\n# {plugin.name}: get a free key at {plugin.key_url}\n{plugin.key} =\n"
                have[plugin.key] = ""
        if text:
            # Only the owner may read it.
            with open(os.open(FILE, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as f:
                f.write(text)
    except OSError as error:
        log.error("keys.txt could not be written: %s", error)

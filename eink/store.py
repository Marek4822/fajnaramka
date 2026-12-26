"""Small JSON files that survive power cuts."""
import json
import logging
import os
import threading
from pathlib import Path

log = logging.getLogger(__name__)


def write_atomic(path, data):
    """Write bytes so that readers see either the old file or the new one."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{threading.get_ident()}.tmp")
    with open(temp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)


class JsonStore(dict):
    """A dict backed by a file. Change it through update(), which also saves."""

    def __init__(self, path):
        super().__init__()
        self.path = Path(path)
        self._lock = threading.Lock()
        try:
            super().update(json.loads(self.path.read_text()))
        except FileNotFoundError:
            pass
        except (ValueError, TypeError):
            log.error("%s is damaged, starting fresh (kept as .broken)", self.path)
            os.replace(self.path, self.path.with_suffix(".broken"))

    def update(self, *args, **kwargs):
        with self._lock:
            super().update(*args, **kwargs)
            write_atomic(self.path, json.dumps(self, indent=1).encode())

#!/usr/bin/env python3
"""Starts the frame: `python3 run.py`, then open http://localhost:8080"""
import logging
import os
import signal
import sys
import threading
from pathlib import Path

import waitress

from eink import keys, system
from eink.engine import Engine
from eink.panel import create_driver
from eink.plugin import load_plugins
from eink.web import create_app


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s", stream=sys.stdout)
    data_dir = Path(os.environ.get("EINK_DATA") or system.ROOT / "data")
    port = int(os.environ.get("EINK_PORT", 8080))

    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    engine = Engine(create_driver(), data_dir)
    engine.plugins, load_errors = load_plugins(engine, data_dir)
    keys.prepare(engine.plugins.values())
    server = waitress.create_server(create_app(engine, load_errors, stop),
                                    host="0.0.0.0", port=port, threads=4)
    threading.Thread(target=server.run, name="web", daemon=True).start()
    engine.start()
    system.watch_for_new_code(stop)
    logging.info("open http://localhost:%d", port)

    stop.wait()
    logging.info("stopping (waits for a running refresh)")
    engine.stop()


if __name__ == "__main__":
    main()

"""Builds and calls refine.c, which makes the dithering dots hard to see.

It is compiled on the machine itself the first time it is needed (a few seconds),
and again whenever refine.c changes. Without a C compiler the frame still works,
only with coarser dots.
"""
import ctypes
import hashlib
import logging
import os
import platform
import shutil
import subprocess
import threading
from pathlib import Path

log = logging.getLogger(__name__)
SOURCE = Path(__file__).with_name("refine.c")
BUILD = Path(__file__).resolve().parent.parent / "build"

# Eye model: blur (in dots) for lightness and for colour, and how much colour counts.
# Tuned for the least visible grain on photos.
SIGMA_LIGHT, SIGMA_COLOUR, WEIGHT_COLOUR = 0.9, 1.6, 0.6
PASSES = 8

_lock = threading.Lock()
_library = None     # None: not tried yet, False: not available


def _build():
    tag = hashlib.sha1(SOURCE.read_bytes() + platform.machine().encode()).hexdigest()[:12]
    target = BUILD / f"refine-{tag}.so"
    if not target.exists():
        compiler = shutil.which("cc") or shutil.which("gcc")
        if not compiler:
            raise OSError("no C compiler, install gcc for finer dots")
        BUILD.mkdir(exist_ok=True)
        temp = BUILD / f"refine-{os.getpid()}.tmp"
        command = [compiler, "-O3", "-ffast-math", "-shared", "-fPIC", "-o", str(temp), str(SOURCE), "-lm"]
        for extra in (["-march=native"], []):
            result = subprocess.run(command + extra, capture_output=True, text=True, timeout=120)
            if result.returncode == 0:
                break
        else:
            raise OSError(f"could not compile refine.c: {result.stderr[-400:]}")
        os.replace(temp, target)
        for old in BUILD.glob("refine-*.so"):
            if old != target:
                old.unlink()
    library = ctypes.CDLL(str(target))
    library.refine.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p,
                               ctypes.c_int, ctypes.c_int, ctypes.c_int] + [ctypes.c_float] * 3
    library.refine.restype = ctypes.c_int
    return library


def available():
    global _library
    with _lock:
        if _library is None:
            try:
                _library = _build()
            except Exception as error:
                log.warning("fine dithering is off: %s", error)
                _library = False
        return bool(_library)


def refine(rgb, start, size, inks):
    """rgb: target pixels. start: ink number per pixel. inks: RGB colours.
    Returns better ink numbers, or `start` if the library is not available."""
    if not available():
        return start
    def linear(value):
        return (value / 255) ** 2.2
    curve = (ctypes.c_float * 256)(*map(linear, range(256)))
    flat = [linear(v) for ink in inks for v in ink]
    out = ctypes.create_string_buffer(start, len(start))
    # ctypes lets other threads run meanwhile, so the website stays quick.
    done = _library.refine(rgb, curve, (ctypes.c_float * len(flat))(*flat), len(inks), out,
                           size[0], size[1], PASSES, SIGMA_LIGHT, SIGMA_COLOUR, WEIGHT_COLOUR)
    return out.raw if done >= 0 else start

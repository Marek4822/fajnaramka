"""Things about the machine itself: version, health, reboot, restart after git pull."""
import logging
import os
import re
import subprocess
import threading
from pathlib import Path

log = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent.parent
UNDER_SYSTEMD = "INVOCATION_ID" in os.environ


def git_commit():
    """Current commit id, read straight from .git (no process to start)."""
    git = ROOT / ".git"
    try:
        head = (git / "HEAD").read_text().strip()
        if not head.startswith("ref: "):
            return head
        ref = head[5:]
        if (git / ref).exists():
            return (git / ref).read_text().strip()
        match = re.search(rf"^([0-9a-f]+) {re.escape(ref)}$", (git / "packed-refs").read_text(), re.M)
        return match and match[1]
    except OSError:
        return None


RUNNING_COMMIT = git_commit()


def watch_for_new_code(stop_event):
    """After `git pull`, stop the app; systemd starts it again with the new code."""
    def watch():
        while not stop_event.wait(5):
            if git_commit() != RUNNING_COMMIT and not (ROOT / ".git" / "index.lock").exists():
                stop_event.wait(2)
                log.info("new version found, restarting")
                stop_event.set()
    if UNDER_SYSTEMD and RUNNING_COMMIT:
        threading.Thread(target=watch, name="updates", daemon=True).start()


def power(action):
    """action: reboot or poweroff. Allowed by the sudoers file from install.sh."""
    result = subprocess.run(["sudo", "-n", "/usr/bin/systemctl", action],
                            capture_output=True, text=True, timeout=20)
    if result.returncode:
        raise ValueError(result.stderr.strip() or f"{action} was refused")


def _read(path):
    try:
        return Path(path).read_text()
    except OSError:
        return ""


def info():
    memory = dict(re.findall(r"^(\w+):\s+(\d+)", _read("/proc/meminfo"), re.M))
    total, free = int(memory.get("MemTotal", 0)), int(memory.get("MemAvailable", 0))
    disk = os.statvfs(ROOT)
    temperature = _read("/sys/class/thermal/thermal_zone0/temp").strip()
    return {
        "version": RUNNING_COMMIT[:7] if RUNNING_COMMIT else None,
        "machine": _read("/proc/device-tree/model").strip("\0\n") or None,
        "temperature": int(temperature) / 1000 if temperature.lstrip("-").isdigit() else None,
        "memory_used": round(100 * (total - free) / total) if total else None,
        "disk_free": disk.f_bavail * disk.f_frsize,
        "uptime": float((_read("/proc/uptime") or "0").split()[0]),
        "can_restart": UNDER_SYSTEMD,
    }

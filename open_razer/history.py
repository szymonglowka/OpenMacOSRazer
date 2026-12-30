"""Battery history and an estimate of the time left."""

import csv
import os
import time

from open_razer import settings

KEEP = 90 * 86400          # seconds of history to keep
SAME_LEVEL_EVERY = 3600    # seconds between entries while the level does not change
MIN_DROP, MIN_SPAN = 3, 2 * 3600  # percent and seconds needed for an estimate


def _path():
    return os.path.join(settings.CONFIG_DIR, "battery_history.csv")


def _rows():
    try:
        with open(_path(), newline="") as f:
            for row in csv.reader(f):
                try:
                    yield int(row[0]), int(row[1], 16), int(row[2]), row[3] == "1"
                except (IndexError, ValueError):
                    continue
    except FileNotFoundError:
        return


def load(pid) -> list:
    """[(time, percent, charging), ...], oldest first."""
    return [(t, level, charging) for t, p, level, charging in _rows() if p == pid]


def record(pid, level, charging, now=None):
    now = int(time.time() if now is None else now)
    rows = list(_rows())
    last = next((r for r in reversed(rows) if r[1] == pid), None)
    if last and last[2:] == (level, charging) and now - last[0] < SAME_LEVEL_EVERY:
        return
    rows.append((now, pid, level, charging))
    os.makedirs(settings.CONFIG_DIR, exist_ok=True)
    temp = _path() + ".tmp"
    with open(temp, "w", newline="") as f:
        csv.writer(f).writerows((t, f"{p:04X}", v, int(c)) for t, p, v, c in rows if now - t < KEEP)
    os.replace(temp, _path())


def seconds_left(points):
    """Estimate from the current discharge, or None while there is too little data."""
    if not points or points[-1][2]:
        return None
    start = points[-1]
    for point in reversed(points[:-1]):
        if point[2] or point[1] < start[1]:  # charged, or got new batteries, after this point
            break
        start = point
    end = points[-1]
    drop, span = start[1] - end[1], end[0] - start[0]
    if drop < MIN_DROP or span < MIN_SPAN:
        return None
    return end[1] * span / drop


def describe(seconds) -> str:
    if seconds is None:
        return ""
    hours = seconds / 3600
    number, unit = (round(hours / 24), "day") if hours >= 48 else (max(1, round(hours)), "hour")
    return f"about {number} {unit}{'' if number == 1 else 's'} left"

#!/usr/bin/env python3
"""Draw the moving keyboards of the README with the code that lights the real ones.

    python3 scripts/draw_docs.py
"""

import sys
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from open_razer import keyboard_show as show  # noqa: E402
from open_razer.devices import DEVICES  # noqa: E402
from open_razer.onboard_layouts import BLACKWIDOW_V4_PRO_KEYS  # noqa: E402

FRAME = DEVICES[0x028D]["frame"]
PLACES = show.cells(FRAME)
OWN_LIGHTS = show.everywhere(FRAME, (125, 125, 135))
UNIT, GAP, MARGIN = 44, 4, 30
CAPTION = 58
ISO_ONLY, US_BACKSLASH = {(3, 13), (4, 2)}, (2, 14)


def keys():
    """[(row, column, label, x, y, width, height)]: both lists name the keys of a row from left to right."""
    result = []
    for row, names in enumerate(show.KEY_LABELS):
        y = 0 if row == 0 else row + 0.25
        columns = [col for col, name in enumerate(names.split(","))
                   if (row, col) == US_BACKSLASH or name not in ("", "M6", "Logo") and (row, col) not in ISO_ONLY]
        drawn = sorted((key for key in BLACKWIDOW_V4_PRO_KEYS if key[3] == y and (key[0] < 0xA5 or key[0] > 0xD1)),
                       key=lambda key: key[2])
        assert len(columns) == len(drawn), (row, len(columns), [key[1] for key in drawn])
        result += [(row, col, *key[1:]) for col, key in zip(columns, drawn, strict=True)]
    return result


def draw(name, title, frames, captions, area=(-1.35, 0, 22.5, 6.25), still=0):
    """frames: [(seconds, picture)], captions: [(seconds, text)], area: left, top, right, bottom in keys.
    `still` is the frame for people who do not want movement."""
    left, top, right, bottom = area
    width, height = (right - left) * UNIT + 2 * MARGIN, (bottom - top) * UNIT + 2 * MARGIN + CAPTION
    length = sum(seconds for seconds, _ in frames)
    styles, classes, shapes = [], {}, []
    for row, col, text, x, y, w, h in keys():
        if not (left <= x < right and top <= y < bottom):
            continue
        colors = tuple("#%02x%02x%02x" % tuple(picture[row, col]) for _, picture in frames)
        if colors not in classes:
            classes[colors] = f"k{len(classes)}"
            styles.append(_animation(classes[colors], "color", colors, [s for s, _ in frames], length, still))
        x, y = (x - left) * UNIT + MARGIN, (y - top) * UNIT + MARGIN + CAPTION
        w, h = min(w, right - left) * UNIT - GAP, h * UNIT - GAP
        size = 15 if len(text) == 1 else 11
        shapes.append(
            f'<g class="{classes[colors]}"><rect class="cap" x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="7"/>'
            f'<rect class="glow" x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="7"/>'
            f'<text x="{x + w / 2:g}" y="{y + h / 2 + size * 0.36:g}" font-size="{size}">{escape(text)}</text></g>')
    moment, begin = sum(seconds for seconds, _ in frames[:still]), 0
    for index, (seconds, _) in enumerate(captions):
        if begin <= moment:
            still_caption = index
        begin += seconds
    for index, (_, text) in enumerate(captions):
        shown = ["1" if i == index else "0" for i in range(len(captions))]
        styles.append(_animation(f"c{index}", "opacity", shown, [s for s, _ in captions], length, still_caption))
        shapes.append(f'<text class="caption c{index}" x="{width / 2:g}" y="{MARGIN + 22}">{escape(text)}</text>')
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:g} {height:g}" role="img">
<title>{escape(title)}</title>
<style>
text {{ font-family: -apple-system, "SF Pro Text", "Segoe UI", Helvetica, Arial, sans-serif; text-anchor: middle; }}
g text {{ fill: currentColor; font-weight: 600; }}
.cap {{ fill: #1c1c1c; }}
.glow {{ fill: currentColor; fill-opacity: .2; stroke: currentColor; stroke-opacity: .55; stroke-width: 1.5; }}
.caption {{ fill: #f2f2f0; font-size: 25px; font-weight: 600; }}
{chr(10).join(styles)}
@media (prefers-reduced-motion: reduce) {{ * {{ animation: none !important; }} }}
</style>
<rect width="100%" height="100%" rx="20" fill="#080808"/>
{chr(10).join(shapes)}
</svg>
"""
    path = ROOT / "docs" / f"{name}.svg"
    path.write_text(svg)
    print(f"{path.relative_to(ROOT)}: {len(svg) // 1000} KB")


def _animation(name, what, values, seconds, length, still):
    rule = f".{name} {{ {what}: {values[still]};"
    if len(set(values)) == 1:
        return rule + " }"
    steps, now, last = [], 0, None
    for value, duration in zip(values, seconds, strict=True):
        if value != last:
            steps.append(f"{100 * now / length:.2f}%{{{what}:{value}}}")
        last, now = value, now + duration
    return f"{rule} animation: {name} {length:g}s step-end infinite; }}\n@keyframes {name} {{{''.join(steps)}}}"


def claude():
    asking = {PLACES["M1"]: show.GREEN, PLACES["M2"]: show.RED}
    working = [(0.125, {**OWN_LIGHTS, **show.claude_picture("working", FRAME, i / 8)}) for i in range(32)]
    waiting = [(0.5, {**show.claude_picture("waiting", FRAME, i / 2), **asking}) for i in range(1, 11)]
    done = [(2, show.claude_picture("done", FRAME, 0)), (1.5, OWN_LIGHTS)]
    draw("keyboard-claude", "The keyboard shows a blue wave while Claude works, blinks red with a green M1 and a red "
         "M2 when it asks for permission, and turns green when it is done", working + waiting + done,
         [(4, "Claude is working"), (5, "Claude asks: M1 = yes, M2 = no"), (2, "Done"),
          (1.5, "Back to your own lights")], still=32)


def timer():
    total = 600
    frames = [(1, {**OWN_LIGHTS, **show.countdown_picture(0, total, PLACES, now)}) for now in range(1, total - 60, 60)]
    frames += [(0.5, {**OWN_LIGHTS, **show.countdown_picture(0, total, PLACES, total - 30 + i / 2)}) for i in range(6)]
    draw("keyboard-timer", "The keys 1 to 0 go out one by one and blink red in the last minute", frames,
         [(9, "Timer: 10 minutes"), (3, "Last minute")], area=(0, 0, 15, 3.25), still=4)


def battery():
    levels = [100, 85, 70, 55, 40, 30, 20, 10, 5]
    frames = [(1, {**OWN_LIGHTS, **show.battery_picture(level, PLACES)}) for level in levels]
    draw("keyboard-battery", "F1 to F12 show the battery of the mouse", frames,
         [(1, f"Mouse battery: {level}%") for level in levels], area=(0, 0, 15, 3.25), still=3)


if __name__ == "__main__":
    claude()
    timer()
    battery()

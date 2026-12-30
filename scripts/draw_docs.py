#!/usr/bin/env python3
"""Draw the moving keyboards of the README with the code that lights the real ones.

    python3 scripts/draw_docs.py
"""

import math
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
    _save(name, width, height, title, styles, "\n".join(shapes))


def _save(name, width, height, title, styles, shapes):
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:g} {height:g}" role="img">
<title>{escape(title)}</title>
<style>
text {{ font-family: -apple-system, "SF Pro Text", "Segoe UI", Helvetica, Arial, sans-serif; text-anchor: middle; }}
text {{ fill: currentColor; font-weight: 600; }}
.cap {{ fill: #1c1c1c; }}
.glow {{ fill: currentColor; fill-opacity: .2; stroke: currentColor; stroke-opacity: .55; stroke-width: 1.5; }}
.caption {{ fill: #f2f2f0; font-size: 25px; }}
{chr(10).join(styles)}
@media (prefers-reduced-motion: reduce) {{ * {{ animation: none !important; }} }}
</style>
<rect width="100%" height="100%" rx="20" fill="#080808"/>
{shapes}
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
    """One layer for each state. The browser moves the wave itself, so it is smooth and costs little."""
    states = [("work", 6.3, "Claude is working"), ("ask", 5, "Claude asks: M1 = yes, M2 = no"), ("done", 2, "Done"),
              ("own", 1.7, "Back to your own lights")]
    fade, length = 0.35, sum(seconds for _, seconds, _ in states)
    width, height = 23.85 * UNIT + 2 * MARGIN, 6.25 * UNIT + 2 * MARGIN + CAPTION
    caps, columns = [], {}
    for _, col, text, x, y, w, h in keys():
        x, y, w, h = (x + 1.35) * UNIT + MARGIN, y * UNIT + MARGIN + CAPTION, w * UNIT - GAP, h * UNIT - GAP
        size = 15 if len(text) == 1 else 11
        box = f'x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="7"'
        caps.append(f'<rect {box}/>')
        group = text if text in ("M1", "M2") else f"c{col}"
        columns.setdefault(group, []).append(
            f'<rect class="glow" {box}/><text x="{x + w / 2:g}" y="{y + h / 2 + size * 0.36:g}" font-size="{size}">'
            f'{escape(text)}</text>')
    period = 2 * math.pi / show.WAVE_SPEED
    rules, begin = [], 0
    for name, seconds, _ in states:
        a, b, c, d = (100 * t / length for t in (begin, begin + fade, begin + seconds, begin + seconds + fade))
        if begin == 0:  # fades in where the last one fades out
            steps = f"0%{{opacity:0}}{b:.2f}%{{opacity:1}}{c:.2f}%{{opacity:1}}{d:.2f}%{{opacity:0}}100%{{opacity:0}}"
        else:
            steps = f"0%{{opacity:0}}{a:.2f}%{{opacity:0}}{b:.2f}%{{opacity:1}}{min(c, 100):.2f}%{{opacity:1}}"
            steps += f"{d:.2f}%{{opacity:0}}100%{{opacity:0}}" if d < 100 else ""
        rules.append(f".{name} {{ opacity: {int(name == 'ask')}; animation: {name} {length:g}s linear infinite; }}\n"
                     f"@keyframes {name} {{{steps}}}")
        begin += seconds
    everything = "".join(f'<use href="#{group}"/>' for group in columns)
    rest = "".join(f'<use href="#{group}"/>' for group in columns if group not in ("M1", "M2"))
    # 0.15 to 1 as in claude_picture(); a sine is an ease-in-out from one end to the other
    waves = ""
    for group in columns:
        col = int(group[1:]) if group[0] == "c" else 0
        delay = col / show.WAVE_LENGTH / show.WAVE_SPEED - 2 * period
        waves += f'<use href="#{group}" class="wave" style="animation-delay:{delay:.2f}s"/>'
    colors = {"work": show.BLUE, "ask": show.RED, "done": show.GREEN, "own": (125, 125, 135)}
    inside = {"work": waves, "done": everything, "own": everything,
              "ask": f'<g class="blink">{rest}</g><use href="#M1" color="{_hex(show.GREEN)}"/><use href="#M2"/>'}
    layers = "\n".join(
        f'<g class="{name}" color="{_hex(colors[name])}"><text class="caption" x="{width / 2:g}" y="{MARGIN + 22}">'
        f'{escape(text)}</text>{inside[name]}</g>' for name, _, text in states)
    keys_of = "\n".join(f'<g id="{group}">{"".join(shapes)}</g>' for group, shapes in columns.items())
    _save("keyboard-claude", width, height, "The keyboard shows a blue wave while Claude works, blinks red with a "
          "green M1 and a red M2 when it asks for permission, and turns green when it is done",
          [*rules, f".wave {{ animation: wave {period / 2:.4f}s ease-in-out infinite alternate; }}",
           "@keyframes wave {from{opacity:.15}to{opacity:1}}",
           ".blink { animation: blink 1s ease-in-out infinite; }",
           "@keyframes blink {0%,40%{opacity:1}50%,90%{opacity:.27}100%{opacity:1}}"],
          f'<defs>{keys_of}</defs>\n<g class="cap">{"".join(caps)}</g>\n{layers}')


def _hex(color):
    return "#%02x%02x%02x" % tuple(color)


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

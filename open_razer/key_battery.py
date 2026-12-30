"""The battery of a mouse, shown on the F1-F12 keys of a keyboard with lights for each key."""

import logging
import time

from open_razer import hardware as razer
from open_razer import state

logger = logging.getLogger(__name__)

# Key positions of a full-size keyboard in OpenRazer's matrix, column by column ("" = no known key).
KEY_LABELS = [
    "M6,Esc,,F1,F2,F3,F4,F5,F6,F7,F8,F9,F10,F11,F12,PrS,ScL,Pau,,,Logo,",
    "M1,`,1,2,3,4,5,6,7,8,9,0,-,=,Bksp,Ins,Home,PgU,Num,/,*,-",
    "M2,Tab,Q,W,E,R,T,Y,U,I,O,P,[,],,Del,End,PgD,7,8,9,+",
    "M3,Caps,A,S,D,F,G,H,J,K,L,;,',#,Ret,,,,4,5,6,",
    "M4,Shift,\\,Z,X,C,V,B,N,M,COMMA,.,/,,Shift,,Up,,1,2,3,Ent",
    "M5,Ctrl,Cmd,Opt,,,,Space,,,,Opt,Fn,Menu,Ctrl,Left,Down,Right,,0,.,",
]


def key_label(row, col, frame):
    """Names are only known for the layout of full-size keyboards."""
    if frame["rows"] < 6 or frame["cols"] < 22 or row >= len(KEY_LABELS):
        return ""
    labels = KEY_LABELS[row].split(",")
    return labels[col].replace("COMMA", ",") if col < len(labels) else ""


RED, OFF = (255, 0, 0), (0, 0, 0)


def color_of(level):
    return RED if level <= 10 else (255, 110, 0) if level <= 30 else (184, 255, 61)


def _function_keys(frame):
    """Lights of F1 to F12, or [] if the layout is not known."""
    cells = {key_label(0, col, frame): (0, col) for col in range(frame["cols"])}
    keys = [cells.get(f"F{number}") for number in range(1, 13)]
    return keys if all(keys) else []


def keyboards(devices):
    return [d for d in devices if "frame" in d["spec"] and _function_keys(d["spec"]["frame"])]


def _wanted_effect(device):
    return state.current_effect(device, "all")


def _base_colors(device):
    """The colors under the battery, or None while the keyboard plays an animation of its own."""
    effect, frame = _wanted_effect(device), device["spec"]["frame"]
    if effect.get("effect") == "custom":
        return state.key_colors(device["pid"])
    if effect.get("effect") in ("static", "none"):
        color = effect.get("color", OFF) if effect["effect"] == "static" else OFF
        return {(row, col): tuple(color) for row in range(frame["rows"]) for col in range(frame["cols"])}
    return None


def with_battery(colors, frame, level) -> dict:
    keys = _function_keys(frame)
    lit = max(1, round(level / 100 * len(keys)))
    return {**colors, **{key: color_of(level) if i < lit else OFF for i, key in enumerate(keys)}}


def show(device, level) -> bool:
    """Put the battery on the F keys. -> False if the current effect leaves no room for it"""
    colors = _base_colors(device)
    if colors is None:
        return False
    razer.set_key_colors(device, with_battery(colors, device["spec"]["frame"], level))
    return True


def hide(device, effect=None):
    """Bring back what the user chose."""
    effect = dict(effect or _wanted_effect(device))
    if effect.get("effect") == "custom":
        razer.set_key_colors(device, state.key_colors(device["pid"]))
    elif effect:
        razer.set_effect(device, "all", **effect)


def flash(device, times=3, pause=0.35):
    """Blink red. Restores the lights also if a step fails."""
    frame = device["spec"]["frame"]
    cells = [(row, col) for row in range(frame["rows"]) for col in range(frame["cols"])]
    effect = dict(_wanted_effect(device))  # asked first: the blinking replaces it
    try:
        for _ in range(times):
            for color in (RED, OFF):
                razer.set_key_colors(device, dict.fromkeys(cells, color))
                time.sleep(pause)
    finally:
        hide(device, effect)

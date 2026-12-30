"""Profiles that people can read and share, unlike the ones saved from a device.

A recipe is a small JSON object. It comes from the gallery on GitHub or from Claude, so
nothing in it is trusted: it can only set lights, DPI and simple shortcuts, never macros
or actions on the Mac.
"""

import json
import os
import re
import shutil
import subprocess
import urllib.parse

from open_razer import actions, keyboard_show, onboard, state
from open_razer.hardware import RazerError

GALLERY = "https://raw.githubusercontent.com/szymonglowka/OpenMacOSRazer/main/gallery/recipes.json"
SHARE = "https://github.com/szymonglowka/OpenMacOSRazer/issues/new?"
EFFECTS = ("static", "breathing", "spectrum", "wave", "none", "keys")
TEXTS = {"name": 60, "description": 300, "author": 60}
_COLOR = re.compile(r"#[0-9a-fA-F]{6}")

BUTTON = {"type": "object", "additionalProperties": False, "required": ["button", "shortcut"],
          "properties": {"button": {"type": "string"}, "shortcut": {"type": "string"}}}
KEY = {"type": "object", "additionalProperties": False, "required": ["key", "color"],
       "properties": {"key": {"type": "string"}, "color": {"type": "string"}}}
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["name", "description"], "properties": {
    "name": {"type": "string"}, "description": {"type": "string"},
    "dpi": {"type": "integer"}, "brightness": {"type": "integer"},
    "effect": {"type": "string", "enum": list(EFFECTS)}, "color": {"type": "string"},
    "keys": {"type": "array", "items": KEY}, "buttons": {"type": "array", "items": BUTTON}}}


# --- Reading ---------------------------------------------------------------------------

def _button_names() -> dict:
    """{lower-case name: (pid, button)}"""
    return {name.lower(): (pid, button) for pid, layout in onboard.ONBOARD.items()
            for button, name in layout["names"].items() if button not in layout.get("locked", ())}


def parse_shortcut(text) -> bytes:
    """The function for "⌘C", "F5" or "Play / Pause". Raises ValueError."""
    signs = ""
    while text and text[0] in onboard.MODIFIERS and text not in onboard.USAGES:
        signs, text = signs + text[0], text[1:]
    if text in onboard.USAGES:
        function = keyboard_show.shortcut(text, sorted(set(signs)))
        if function in map(actions.slot_function, range(len(actions.SLOTS))):
            raise ValueError("this shortcut starts actions on the Mac")
        return function
    if not signs and text in onboard.MEDIA_USAGES:
        return onboard.media(onboard.MEDIA_USAGES[text])
    raise ValueError(f"Unknown key: {text[:30]}")


def check(recipe) -> dict:
    """A clean copy. Raises RazerError if anything in it is wrong."""
    try:
        if not isinstance(recipe, dict) or set(recipe) - {*SCHEMA["properties"], "author"}:
            raise ValueError("unknown fields")
        result = {}
        for key, longest in TEXTS.items():
            value = recipe.get(key, "")
            if not isinstance(value, str) or len(value) > longest or key == "name" and not value.strip():
                raise ValueError(key)
            result[key] = " ".join(value.split())
        for key, low, high in (("dpi", 100, 50000), ("brightness", 0, 100)):
            if key in recipe:
                if type(recipe[key]) is not int or not low <= recipe[key] <= high:
                    raise ValueError(key)
                result[key] = recipe[key]
        if "effect" in recipe:
            if recipe["effect"] not in EFFECTS:
                raise ValueError("effect")
            result["effect"] = recipe["effect"]
        if "color" in recipe:
            result["color"] = _color(recipe["color"])
        result["keys"] = [{"key": str(item["key"])[:10], "color": _color(item["color"])}
                          for item in recipe.get("keys", [])[:150]]
        result["buttons"] = []
        names = _button_names()
        for item in recipe.get("buttons", [])[:150]:
            if item["button"].lower() not in names:
                raise ValueError(f"unknown button {item['button'][:30]}")
            parse_shortcut(item["shortcut"])
            result["buttons"].append({"button": item["button"], "shortcut": item["shortcut"]})
        return result
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise RazerError(f"This profile cannot be used: {e}") from e


def _color(text) -> str:
    if not isinstance(text, str) or not _COLOR.fullmatch(text):
        raise ValueError("wrong color")
    return text.lower()


def _rgb(text):
    return list(bytes.fromhex(text[1:]))


def lines(recipe) -> list:
    """What a recipe changes, in words."""
    result = []
    if "dpi" in recipe:
        result.append(f"{recipe['dpi']} DPI")
    if "effect" in recipe:
        names = {"none": "Lights off", "keys": "Colors for single keys", "spectrum": "All colors in turn"}
        color = f" in {recipe['color']}" if "color" in recipe and recipe["effect"] in ("static", "breathing") else ""
        result.append(names.get(recipe["effect"], recipe["effect"].capitalize() + " light") + color)
    if "brightness" in recipe:
        result.append(f"Brightness {recipe['brightness']}%")
    colors = {}
    for item in recipe["keys"]:
        colors.setdefault(item["color"], []).append(item["key"])
    result += [f"{color}: {' '.join(keys)}" for color, keys in colors.items()]
    if recipe.get("effect") == "keys" and "color" in recipe:
        result.append(f"{recipe['color']}: all other keys")
    result += [f"{item['button']}: {item['shortcut']}" for item in recipe["buttons"]]
    return result or ["Changes nothing"]


# --- From and to profiles ----------------------------------------------------------------

def to_profile(recipe, devices) -> dict:
    """The profile for these devices. What the recipe does not mention stays as it is now."""
    return {f"{d['pid']:04X}": _change(recipe, d, state.capture(d)) for d in devices}


def _change(recipe, device, saved):
    spec = device["spec"]
    if "dpi" in recipe and "dpi" in saved:
        saved["dpi"] = [min(recipe["dpi"], spec["dpi"]["max"])] * 2
    effect, color = recipe.get("effect"), _rgb(recipe.get("color", "#ffffff"))
    for zone, zone_state in saved["zones"].items():
        if "brightness" in recipe and "brightness" in zone_state:
            zone_state["brightness"] = recipe["brightness"]
        if effect == "keys" and "frame" in spec and zone == "all":
            places = keyboard_show.cells(spec["frame"])
            colors = keyboard_show.everywhere(spec["frame"], tuple(color)) if "color" in recipe else {}
            colors.update({places[k["key"]]: tuple(_rgb(k["color"])) for k in recipe["keys"] if k["key"] in places})
            zone_state["effect"] = {"effect": "custom"}
            saved["keys"] = state.pack_colors(colors)
        elif effect:
            wanted = "static" if effect == "keys" else effect
            if wanted in spec["zones"][zone].get("effects", {}):
                zone_state["effect"] = {"effect": wanted, "color": color}
    names = _button_names()
    for item in recipe["buttons"]:
        pid, button = names[item["button"].lower()]
        if pid == device["pid"] and "buttons" in saved:
            saved["buttons"][f"{button:03X}"] = {"function": parse_shortcut(item["shortcut"]).hex()}
    return saved


def from_devices(name, description, devices) -> dict:
    """The current settings as a recipe. Macros and actions on this Mac are left out."""
    recipe = {"name": name, "description": description, "keys": [], "buttons": []}
    for device in devices:
        saved = state.capture(device)
        if "dpi" in saved:
            recipe["dpi"] = saved["dpi"][0]
        for zone_state in saved["zones"].values():
            effect = zone_state.get("effect", {})
            kind = "keys" if effect.get("effect") == "custom" else effect.get("effect")
            if kind in EFFECTS and recipe.get("effect") != "keys":
                recipe["effect"] = kind
                if kind in ("static", "breathing") and "color" in effect:
                    recipe["color"] = "#%02x%02x%02x" % tuple(effect["color"])
                else:
                    recipe.pop("color", None)
            if "brightness" in zone_state:
                recipe["brightness"] = zone_state["brightness"]
        if "keys" in saved:
            places = keyboard_show.cells(device["spec"]["frame"])
            recipe["keys"] = [{"key": key, "color": saved["keys"][f"{row},{col}"]}
                              for key, (row, col) in places.items() if f"{row},{col}" in saved["keys"]]
        for button, entry in saved.get("buttons", {}).items():
            layout, function = onboard.layout(device), bytes.fromhex(entry["function"])
            text = onboard.describe(function)
            try:
                same = parse_shortcut(text) == function
            except ValueError:
                same = False
            if same and "action" not in entry and int(button, 16) in layout["names"]:
                recipe["buttons"].append({"button": layout["names"][int(button, 16)], "shortcut": text})
    return check(recipe)


def share_url(recipe) -> str:
    """A filled-in GitHub form. Nothing is sent before the user presses the button there."""
    text = json.dumps(recipe, ensure_ascii=False, indent=1)
    body = f"Please add this profile to the gallery.\n\n```json\n{text}\n```\n"
    url = SHARE + urllib.parse.urlencode({"title": f"Profile: {recipe['name']}", "body": body})
    if len(url) > 7500:
        raise RazerError("This profile has too many key colors for a GitHub form.")
    return url


# --- Sources -------------------------------------------------------------------------------

def parse_gallery(text) -> list:
    """All usable recipes. A damaged one does not hide the others."""
    result = []
    try:
        found = json.loads(text)["recipes"][:200]
    except (ValueError, KeyError, TypeError, RecursionError) as e:
        raise RazerError("The gallery cannot be read.") from e
    for recipe in found:
        try:
            result.append(check(recipe))
        except RazerError:
            continue
    return result


def load_gallery() -> list:
    try:
        result = subprocess.run(["/usr/bin/curl", "--silent", "--fail", "--proto", "=https", "--max-time", "15",
                                 "--max-filesize", "2000000", "--user-agent", "OpenRazer", GALLERY],
                                capture_output=True, timeout=20, check=True)
    except (OSError, subprocess.SubprocessError) as e:
        raise RazerError("The gallery cannot be reached. Try again later.") from e
    return parse_gallery(result.stdout)


def claude_app() -> bool:
    """Is the Claude desktop app installed?"""
    from AppKit import NSWorkspace
    return NSWorkspace.sharedWorkspace().URLForApplicationWithBundleIdentifier_("com.anthropic.claudefordesktop") \
        is not None


def claude_url(wish, devices) -> str:
    """A new chat in the desktop app, already filled in. The user sends it."""
    text = (f"{_instructions(devices)}\nAnswer with one JSON code block and nothing else. It must match this schema: "
            f"{json.dumps(SCHEMA)}\n\nThe wish: {wish}")
    if len(text) > 14000:
        raise RazerError("This description is too long.")
    return "claude://claude.ai/new?" + urllib.parse.urlencode({"q": text}, quote_via=urllib.parse.quote)


def from_answer(text) -> dict:
    """The recipe in an answer that the user copied."""
    start, end = text.find("{"), text.rfind("}")
    try:
        found = json.loads(text[start:end + 1])
    except (ValueError, RecursionError) as e:
        raise RazerError("There is no profile in the copied text. Copy the whole answer of Claude.") from e
    return check(found)


def claude_path():
    """Apps started from Finder do not know the PATH of the shell."""
    home = os.path.expanduser("~")
    places = [f"{home}/.local/bin/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude"]
    return shutil.which("claude") or next((path for path in places if os.access(path, os.X_OK)), None)


def _instructions(devices) -> str:
    keys = sorted({key for d in keyboard_show.keyboards(devices) for key in keyboard_show.cells(d["spec"]["frame"])})
    buttons = [name for d in devices if onboard.layout(d) for button, name in onboard.layout(d)["names"].items()
               if button in onboard.buttons(d)]
    return (
        "You turn a wish into a settings profile for Razer devices. Answer in the language of the wish. Set only what "
        "the wish needs. For lights on single keys use effect \"keys\", list the keys, and use color for all others.\n"
        f"Devices: {', '.join(d['name'] for d in devices)}\n"
        f"Keys with a light: {' '.join(keys) or 'none'}\nButtons: {', '.join(buttons) or 'none'}\n"
        "A shortcut is any of ⌃⌥⇧⌘ followed by one key name, for example ⌘C, ⇧⌘Z or F5. Key names: "
        f"{', '.join(onboard.USAGES)}. Media keys, without ⌃⌥⇧⌘: {', '.join(onboard.MEDIA_USAGES)}.\n"
        "Colors look like #ff8800. Change a button only if the wish asks for it.")


def ask_claude(wish, devices) -> dict:
    """Let Claude Code write a recipe. It gets no tools and does not see this Mac."""
    path = claude_path()
    if path is None:
        raise RazerError("This needs the Claude app. Install it from claude.com/download and sign in.")
    command = [path, "--print", "--output-format", "json", "--json-schema", json.dumps(SCHEMA), "--tools", "",
               "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence", "--model", "sonnet",
               "--system-prompt", _instructions(devices)]
    try:
        result = subprocess.run(command, input=wish, capture_output=True, text=True, timeout=120, cwd="/",
                                check=False)
        answer = json.loads(result.stdout)
    except subprocess.TimeoutExpired as e:
        raise RazerError("Claude did not answer in time. Try again.") from e
    except (OSError, ValueError) as e:
        raise RazerError("Claude did not answer. Open Claude Code once and check that you are signed in.") from e
    if isinstance(answer, dict) and "authenticate" in str(answer.get("result")):
        raise RazerError("Claude Code is signed out. Run “claude auth login” in Terminal, then try again.")
    if not isinstance(answer, dict) or answer.get("is_error") or not isinstance(answer.get("structured_output"), dict):
        raise RazerError("Claude could not make a profile from this. Try other words.")
    return check(answer["structured_output"])



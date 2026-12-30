"""Shows on the keyboard what Claude Code is doing.

Works in the Claude desktop app and in a terminal. Claude Code runs a small shell script at
certain moments. The script writes one word per session into ~/.config/razer-battery/claude:
working, waiting, done or end. When Claude asks for permission, the script also waits for an
answer from the keyboard; the usual question on the screen stays there and can be answered too.
"""

import contextlib
import json
import os
import shlex
import shutil
import tempfile

from open_razer import settings
from open_razer.hardware import RazerError

CHOICES = {"off": "Off", "asks": "When it needs me or is done", "all": "Also while it works"}
EVENTS = {"UserPromptSubmit": "working", "PostToolUse": "working", "PermissionRequest": "ask", "Stop": "done",
          "SessionEnd": "end"}
WORDS = ("waiting", "done", "working")
FORGET_AFTER = {"working": 900, "waiting": 3600}  # seconds; an interrupted session never says that it stopped

ANSWER_FOR = 120          # seconds that the script waits for an answer
REQUEST_LIFE = 3          # seconds; a script that still waits renews its file twice a second
NEEDS_INPUT = "claude://code/needs-input"  # the desktop app shows the session that waits

# Permission can only be given from the keyboard while the question can be on the screen.
APPS = {"com.anthropic.claudefordesktop", "com.apple.Terminal", "com.googlecode.iterm2", "com.mitchellh.ghostty",
        "dev.warp.Warp-Stable", "net.kovidgoyal.kitty", "org.alacritty", "com.microsoft.VSCode"}

SCRIPT = r"""#!/bin/sh
# Written by Open Razer. Tells it what a Claude Code session is doing; keeps nothing but the session id.
dir="$(dirname "$0")/claude"
input=$(cat)
field() { printf '%s' "$input" | /usr/bin/sed -n 's/.*"'"$1"'" *: *"\([A-Za-z0-9_-]*\)".*/\1/p' | /usr/bin/head -n 1; }
id=$(field session_id)
[ -n "$id" ] && mkdir -p "$dir" || exit 0
if [ "$1" != ask ]; then printf '%s' "$1" > "$dir/$id"; exit 0; fi

printf waiting > "$dir/$id"
case "$(field tool_name)" in ""|AskUserQuestion|ExitPlanMode) exit 0;; esac  # these need more than yes or no
[ -n "$(/usr/bin/find "$dir/.running" -mmin -1 2>/dev/null)" ] || exit 0      # the menu bar app is not running
request="$dir/$id.$$"
printf '' > "$request.answer"
end=$(($(date +%s) + 110))
while [ "$(date +%s)" -lt "$end" ] && [ "$(cat "$dir/$id")" = waiting ]; do
  printf waiting > "$request"
  case "$(cat "$request.answer")" in
    allow) decision='{"behavior":"allow"}';;
    deny) decision='{"behavior":"deny","message":"The user said no on the keyboard."}';;
    *) sleep 0.5; continue;;
  esac
  printf working > "$dir/$id"
  printf '{"hookSpecificOutput":{"hookEventName":"PermissionRequest","decision":%s}}' "$decision"
  break
done
printf end > "$request"
exit 0
"""


def _dir():
    return os.path.join(settings.CONFIG_DIR, "claude")


def script_path():
    return os.path.join(settings.CONFIG_DIR, "claude_status.sh")


def config_path():
    return os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "settings.json")


def status(now, done_for):
    """The most urgent word of all sessions, or None."""
    found = set()
    try:
        entries = list(os.scandir(_dir()))
    except OSError:
        return None
    for entry in entries:
        with contextlib.suppress(OSError, ValueError):
            age = now - entry.stat().st_mtime
            if age > 86400:
                os.remove(entry.path)
                continue
            if "." in entry.name:  # a request
                continue
            with open(entry.path) as f:
                word = f.read(20)
            if word in WORDS and age < FORGET_AFTER.get(word, done_for):
                found.add(word)
    return next((word for word in WORDS if word in found), None)


def request(now):
    """The question that yes or no can answer, or None. Not if there are several: nobody could tell which is meant."""
    waiting = []
    try:
        for entry in os.scandir(_dir()):
            if "." in entry.name[1:] and not entry.name.endswith(".answer") \
                    and now - entry.stat().st_mtime < REQUEST_LIFE:
                with open(entry.path) as f:
                    if f.read(20) == "waiting":
                        waiting.append(entry.name)
    except (OSError, ValueError):
        return None
    return waiting[0] if len(waiting) == 1 else None


def answer(name, allow):
    with open(os.path.join(_dir(), name + ".answer"), "w") as f:
        f.write("allow" if allow else "deny")


def still_running():
    """Tells the script that somebody could answer."""
    os.makedirs(_dir(), exist_ok=True)
    with open(os.path.join(_dir(), ".running"), "w"):
        pass


def _is_ours(group):
    hooks = group.get("hooks") if isinstance(group, dict) else None
    return isinstance(hooks, list) and any(isinstance(h, dict) and "claude_status.sh" in str(h.get("command"))
                                           for h in hooks)


def _read_config(path):
    try:
        with open(path) as f:
            config = json.load(f)
        groups = config.get("hooks", {}).values()
        if not all(isinstance(group, list) for group in groups):
            raise ValueError
        return config
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, AttributeError) as e:
        raise RazerError("The settings of Claude Code cannot be read. Nothing was changed.") from e


def _change_config(connect):
    """Add or remove our hooks. Everything else in the file stays."""
    path = os.path.realpath(config_path())
    config = _read_config(path)
    old = json.dumps(config)
    hooks = {event: [g for g in groups if not _is_ours(g)] for event, groups in config.get("hooks", {}).items()}
    for event, word in EVENTS.items() if connect else ():
        hook = {"type": "command", "command": f"/bin/sh {shlex.quote(script_path())} {word}",
                "timeout": ANSWER_FOR if word == "ask" else 5}
        hooks.setdefault(event, []).append({"hooks": [hook]})
    config["hooks"] = {event: groups for event, groups in hooks.items() if groups}
    if not config["hooks"]:
        del config["hooks"]
    if json.dumps(config) == old:
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path):
            shutil.copy2(path, path + ".open-razer-backup")
        handle, temporary = tempfile.mkstemp(dir=os.path.dirname(path))
        with os.fdopen(handle, "w") as f:
            json.dump(config, f, indent=2, ensure_ascii=False)
            f.write("\n")
        if os.path.exists(path):
            shutil.copymode(path, temporary)
        os.replace(temporary, path)
    except OSError as e:
        raise RazerError(f"The settings of Claude Code cannot be changed: {e.strerror}") from e


def connect():
    try:
        os.makedirs(settings.CONFIG_DIR, exist_ok=True)
        with open(script_path(), "w") as f:
            f.write(SCRIPT)
    except OSError as e:
        raise RazerError(f"Claude Code cannot be connected: {e.strerror}") from e
    _change_config(True)


def disconnect():
    """The script stays: sessions that are already open may still call it."""
    _change_config(False)

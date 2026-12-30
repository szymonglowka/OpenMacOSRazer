"""Shows on the keyboard what Claude Code is doing.

Works in the Claude desktop app and in a terminal. Claude Code runs a small shell script at
certain moments, and the script writes small files into ~/.config/razer-battery/claude:
- <session>: working, done or end
- <session>.<question>.<process>: a question for permission. "waiting" while the script waits for an
  answer from the keyboard, "screen" if only the screen can answer, "end" when it is over.
The usual question on the screen stays there and can be answered too.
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
EVENTS = {"UserPromptSubmit": "working", "PostToolUse": "used", "PostToolUseFailure": "used",
          "PermissionRequest": "ask", "Stop": "done", "SessionEnd": "end"}
WORDS = ("done", "working")
FORGET_AFTER = {"working": 900, "screen": 3600}  # seconds; an interrupted session never says that it stopped

ANSWER_FOR = 120          # seconds that the script waits for an answer
REQUEST_LIFE = 3          # seconds; a script that still waits renews its file twice a second
NEEDS_INPUT = "claude://code/needs-input"  # the desktop app shows the session that waits

# Permission can only be given from the keyboard while the question can be on the screen.
APPS = {"com.anthropic.claudefordesktop", "com.apple.Terminal", "com.googlecode.iterm2", "com.mitchellh.ghostty",
        "dev.warp.Warp-Stable", "net.kovidgoyal.kitty", "org.alacritty", "com.microsoft.VSCode"}

SCRIPT = r"""#!/bin/sh
# Written by Open Razer. Tells it what a Claude Code session is doing.
# Keeps the session id and a checksum of each question, never what is in it.
dir="$(dirname "$0")/claude"
input=$(cat)
get() { printf '%s' "$input" | /usr/bin/plutil -extract "$1" "$2" -o - - 2>/dev/null; }
id=$(get session_id raw)
case "$id" in ""|*[!A-Za-z0-9_-]*) exit 0;; esac
mkdir -p "$dir" || exit 0
question() { { get tool_name raw; get tool_input json; } | /sbin/md5 -q; }
finish() {
  for file in "$dir/$1"*; do
    case "$file" in *.answer) ;; *) [ -f "$file" ] && printf end > "$file";; esac
  done
}

case "$1" in
  ask) ;;
  used) finish "$id.$(question)."; printf working > "$dir/$id"; exit 0;;
  *) finish "$id."; printf '%s' "$1" > "$dir/$id"; exit 0;;
esac

file="$dir/$id.$(question).$$"
case "$(get tool_name raw)" in
  ""|AskUserQuestion|ExitPlanMode) printf screen > "$file"; exit 0;;  # these need more than yes or no
esac
if [ -z "$(/usr/bin/find "$dir/.running" -mmin -1 2>/dev/null)" ]; then  # the menu bar app is not running
  printf screen > "$file"; exit 0
fi
printf '' > "$file.answer"
printf waiting > "$file"
end=$(($(date +%s) + 110))
while [ "$(cat "$file")" = waiting ]; do
  touch "$file"
  case "$(cat "$file.answer")" in
    allow) decision='{"behavior":"allow"}';;
    deny) decision='{"behavior":"deny","message":"The user said no on the keyboard."}';;
    *) [ "$(date +%s)" -lt "$end" ] || { printf screen > "$file"; exit 0; }; sleep 0.5; continue;;
  esac
  printf end > "$file"
  printf '{"hookSpecificOutput":{"hookEventName":"PermissionRequest","decision":%s}}' "$decision"
done
exit 0
"""


def _dir():
    return os.path.join(settings.CONFIG_DIR, "claude")


def script_path():
    return os.path.join(settings.CONFIG_DIR, "claude_status.sh")


def config_path():
    return os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "settings.json")


_words = {}  # {path: (time of the last change, word)}


def _word(entry) -> str:
    """The word in a file. Reads the file only after a change, because this runs several times a second."""
    stamp = entry.stat().st_mtime_ns
    if _words.get(entry.path, (None,))[0] != stamp:
        with open(entry.path) as f:
            _words[entry.path] = (stamp, f.read(20))
    return _words[entry.path][1]


def _look(now, done_for=0):
    """({word of a session}, {name of an open question: can the keyboard answer it?})"""
    words, questions = set(), {}
    try:
        entries = list(os.scandir(_dir()))
    except OSError:
        return words, questions
    for entry in entries:
        with contextlib.suppress(OSError, ValueError):
            age = now - entry.stat().st_mtime
            if age > 86400 or age > 600 and (entry.name.endswith(".answer") or _word(entry) == "end"):
                os.remove(entry.path)
                _words.pop(entry.path, None)
                continue
            if entry.name.startswith(".") or entry.name.endswith(".answer"):
                continue
            word = _word(entry)
            if "." not in entry.name:
                if word in WORDS and age < FORGET_AFTER.get(word, done_for):
                    words.add(word)
            # If its script is gone, Claude Code has stopped it, because the question was answered on the screen.
            elif word == "waiting" and age < REQUEST_LIFE or word == "screen" and age < FORGET_AFTER[word]:
                questions[entry.name] = word == "waiting"
    return words, questions


def status(now, done_for):
    """The most urgent word of all sessions, or None."""
    words, questions = _look(now, done_for)
    return "waiting" if questions else next((word for word in WORDS if word in words), None)


def request(now):
    """The question that yes or no can answer, or None. It must be the only open one: nobody could tell which is
    meant."""
    questions = _look(now)[1]
    name, answerable = next(iter(questions.items()), (None, False))
    return name if answerable and len(questions) == 1 else None


def answer(name, allow):
    with open(os.path.join(_dir(), name + ".answer"), "w") as f:
        f.write("allow" if allow else "deny")


def still_running():
    """Tells the script that somebody could answer."""
    os.makedirs(_dir(), exist_ok=True)
    with open(os.path.join(_dir(), ".running"), "w"):
        pass


def _is_ours(hook):
    return isinstance(hook, dict) and "claude_status.sh" in str(hook.get("command"))


def _without_ours(group):
    """The group without our hook, or None if nothing else is in it."""
    hooks = group.get("hooks") if isinstance(group, dict) else None
    if not isinstance(hooks, list) or not any(map(_is_ours, hooks)):
        return group
    left = [hook for hook in hooks if not _is_ours(hook)]
    return {**group, "hooks": left} if left else None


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
    hooks = {event: [left for group in groups if (left := _without_ours(group)) is not None]
             for event, groups in config.get("hooks", {}).items()}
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
        if os.path.exists(path) and "claude_status.sh" not in old:  # a copy from before we touched it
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


def choose(app_settings, value):
    """One of CHOICES: connect or disconnect Claude Code, then remember it."""
    if value == "off":
        disconnect()
    else:
        connect()
    app_settings.set("claude_keys", value)

# Signals: light a key from your own script

The menu bar app looks for small JSON files in `~/.config/razer-battery/signals/` once a second. Each file lights one key
on keyboards with per-key colors. Use it for a failed build, a new message, or anything else a script can find out.

```json
{"key": "M5", "color": "#ff9500", "blink": false, "open": "https://example.com/task/1"}
```

| Field | Meaning |
|---|---|
| `key` | Name of the key: `M1` to `M5`, `Esc`, `F1`, `Q`, `Space`, … |
| `color` | `#rrggbb` |
| `blink` | Optional, `true` to blink |
| `open` | Optional, an `https://` address. Only for M1 to M5 of the BlackWidow V4 Pro: pressing the lit key opens it |

- Delete the file to turn the key off.
- A file that is not written again for an hour is ignored, so a script that stopped cannot leave a key lit.
- Write to a temporary file first and rename it, so that the app never reads half a file.
- While a key opens a page, its own function is only covered, not deleted. It comes back when the signal is gone.
- M1 and M2 answer Claude Code while it asks for permission, so M3 to M5 are the better choice.

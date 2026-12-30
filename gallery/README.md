# Gallery

Profiles that everybody can load with **Profiles > Gallery…** in the settings window.

To add yours, choose **Profiles > Share current settings…**. The form on GitHub contains the profile as JSON. For a pull
request, add it to `recipes.json` yourself; `pytest` checks the file.

| Field | Meaning |
|---|---|
| `name`, `description`, `author` | Text |
| `dpi`, `brightness` | Number, brightness in percent |
| `effect` | `static`, `breathing`, `spectrum`, `wave`, `none`, or `keys` for colors of single keys |
| `color` | `#rrggbb`; with `keys`, the color of all other keys |
| `keys` | `[{"key": "W", "color": "#b8ff3d"}]` |
| `buttons` | `[{"button": "Back button", "shortcut": "⌘C"}]`, only shortcuts and media keys |

Everything is optional except the name. What a profile does not mention stays as it was. The app shows all changes before
it saves a profile. Macros and actions on the Mac are not possible here, so a profile from a stranger cannot type or start
anything on its own.

# How button functions and macros are stored

Notes for anyone who wants to add another model. The code is in `open_razer/onboard.py`, the button lists are in
`open_razer/onboard_layouts.py`. Everything here was checked on a Basilisk V3 X HyperSpeed (`00B9`) and a BlackWidow
V4 Pro (`028D`) by writing a value and reading it back.

## Button functions

Command class `0x02`, transaction id `0x1F`, 10 bytes of arguments:

`profile, button, layer, category, length, data (5 bytes)`

| | Mouse | Keyboard |
|---|---|---|
| Write | `0x0C` | `0x0D` |
| Read | `0x8C` | `0x8D` |

Profile 1 is stored in the device. Profile 0 is what the device uses right now; writing profile 1 changes both. App
profiles write only profile 0, so they never touch the memory.

Layer 0 is the button alone, layer 1 the button with Hypershift (mouse) or Fn (keyboard) held. In answers the keyboard
repeats the layer; the mouse puts something else in that byte.

Many reads can share one open connection. An answer is usually ready after 4 ms.

| Category | Meaning | Data |
|---|---|---|
| `0x00` | Off | |
| `0x01` | Mouse button | button |
| `0x02` | Key | modifier bits, USB key code |
| `0x03` | Macro, n times | id (2 bytes), n |
| `0x04`, `0x05` | Macro while held, macro on/off | id (2 bytes) |
| `0x06` | DPI | 6 next step, 7 previous step |
| `0x0A` | Media key | USB consumer code (2 bytes) |
| `0x0B` | Double click | button |
| `0x0C` | Hypershift while held | 1 |

## Macros

Command class `0x06`: `0x08` create with a size, `0x09` write 64 bytes at an offset, `0x88` size, `0x89` read,
`0x03` delete, `0x80` count. The mouse answers "not supported" to all of them.

A macro is a list of steps: `01 key` press, `02 key` release, `11 ms` and `12 ms ms` wait. The keyboard stores a macro
completely only when its length is 4 more than a multiple of 8, so the app adds 1 ms waits at the end, then reads the macro
back and compares it.

## DPI button

When its DPI button is pressed, the mouse sends the input report `05 02`, then the horizontal and the vertical DPI with 2
bytes each. It comes from interface 1, not from the one for movement and clicks.

## Mac actions

A button with a Mac action sends F13 to F20 with three modifiers, for example ⌃⌥⇧F13. The menu bar app registers these 32
combinations with `RegisterEventHotKey`, which needs no permission. To paste a text, the keyboard gets a macro: the
combination, a short wait for the clipboard, then ⌘V.

## Rules for new models

- Read every button first and save the answers. They are the factory functions that **Default** writes back.
- Try profile 0 first: it is temporary.
- Never send `0x060A`. It erases the macro memory.
- Write only when the value changes, because flash memory wears out.
- Do not offer to change the left mouse button or the Fn key, so the device always stays usable.

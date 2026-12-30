# Design: macros and mouse buttons

Status: proposal, nothing here is built yet. Simple key remapping exists since 1.3.0 and works without
intercepting input, because macOS does it (`hidutil`). Macros and mouse buttons need more.

## Options

| | A. macOS event tap | B. Device memory |
|---|---|---|
| How | The app receives input events and replaces them | The mapping is written to the device, as Synapse does |
| Works without the app running | No | Yes |
| Extra permission | Accessibility | None |
| Sees what the user types | Yes, if keys are included | No |
| Protocol | Public macOS API | Not in OpenRazer; has to be worked out for each device family |
| Main risk | Privacy, stuck keys, input delay | Writing wrong data to the device |

## Proposal

1. **Mouse buttons first, with option A.** Listen only to extra mouse buttons (middle, back, forward), never to the
   keyboard. Actions: a key shortcut, a media key, or a short sequence of keys.
2. **Off by default.** Accessibility permission is requested only when the user creates the first mapping.
3. **Option B later**, one device at a time, only with a tested way to restore the original mapping.

## Rules

- Do not log or store events.
- Left and right click cannot be remapped, so the Mac always stays usable.
- A sequence has a length limit, releases every key it pressed, and stops when the device disconnects.
- An event tap does not say which device an event came from. Matching a button to the Razer mouse needs a prototype;
  without it, a mapping applies to every connected mouse, and the window must say so.

## Open questions

- Which events do the DPI and profile buttons send, if any? Some may be handled inside the mouse.
- Do games with anti-cheat software accept generated events?

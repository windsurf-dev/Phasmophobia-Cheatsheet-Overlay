# Phasmo Overlay

Always-on-top ghost tracker windows for Phasmophobia, modelled on
[tybayn's Unofficial Phasmophobia Cheat Sheet](https://tybayn.github.io/phasmo-cheat-sheet/).
Everything runs on global hotkeys, so the game keeps focus.

**Set Phasmophobia to Borderless Windowed** (exclusive fullscreen hides overlays).

Start it with `Start Overlay.bat` (or `python overlay.py`).

## Windows

- **Ghosts**: evidence toggles and the remaining ghosts as compact cards in 3 columns, the same
  on every card: name and hunt sanity; evidence (green found, red ruled out) and NO LOS
  for ghosts that never speed up in line of sight (- for the rest); speed and speed class. Blue card borders mark ghosts that
  match your tapped speed.
  Two views: **Comfort** (3-line cards) and **Compact** (one line per ghost: name, evidence,
  speed, and NO LOS for ghosts that never speed up in line of sight, - for the rest; The Mimic shows +ORBS and LOS?; on Apocalypse the evidence is left out). Swap with the COMFORT / COMPACT buttons in
  the title bar in edit mode, or the **Delete** key (rebindable in Controls).
  Resize it freely with the white corner handle: ghosts fill as many columns as fit the width and as many rows as fit
  the height (a "+N more" tile shows if some don't fit). The size you set is a maximum: the
  width snaps to whole columns and the height shrinks when fewer ghosts are left. The − / + buttons in the title bar change its text size.
- **Footsteps**: your tapped footstep speed in m/s (big number) and the bpm you tapped, plus the
  speed and LOS filters. In edit mode a **Ghost speed** slider snaps to 50 / 75 / 100 / 125 / 150%
  to match a custom difficulty's ghost speed. Every ghost speed shown (cards, Tells buttons) is scaled
  by it, and matching uses it too. Your tapped m/s is the real speed, so it doesn't change. Saved.
- **Tells** (edit mode only; TELLS on the toolbar or — hides it): search box and the full ghost list
  on the left (search matches names first, then tells text from 3 letters, e.g. "breaker"; Enter
  picks the top result). Click a ghost to see
  all its tells, plus ▶ buttons that play its footsteps at each of its speeds for 5s, and an LOS
  button that plays the site's line-of-sight ramp (2s at base speed, speeding up over 13s, or
  8.5s for Aswang, to the LOS top speed). The **floor** dropdown picks the sound type: Default,
  Asphalt / Concrete, Carpet, Gravel / Grass, Wood, Metal Stairs, Squishy, Krampus, Forest Spirit,
  Vinyl / Tile. The recordings are the ones the cheat sheet site plays (hosted on zero-network.net),
  saved in `sounds/`; `python download_footsteps.py` re-fetches them (needs `pip install
  miniaudio`). Tempo follows your ghost speed %. Sound stops when you leave edit mode.
- **Timers**: smudge (Demon 60s, standard 90s, Spirit 180s), hunt cooldown (25s, Demon 20s),
  hunt (counts up; press again when the hunt ends and the cooldown starts by itself) and
  paranormal sound (counts up since the last sound; each press restarts it). In edit mode,
  checkboxes next to the Timers title pick which timers the window shows (in edit mode and in game).
- **Map**: map images with breaker, exits, CCTV, locking doors and cursed objects marked.
  Map art by Fantismal / Zero-Network.

## Edit mode (Insert)

Press **Insert** and the overlay takes focus, so the game lets go of your mouse. Then you can:
- drag any window by its title bar
- hide a window with **—**, or show and hide windows from the toolbar at the top
- resize any window with its **the white corner handle** handle (bottom-right): the map resizes freely, the other windows
  scale everything inside them (60%–250%) so nothing gets cut off
- pick a map from the list beside the map
- click evidence, ghosts (to cross them out), filters and timers
- open **CONTROLS** to rebind any hotkey: click its key, then press the new key or mouse button
  (Esc cancels, ✕ unbinds). Middle click and the two side buttons work as `mouse 3/4/5`; left and
  right click can't be bound. A key that's already in use is moved over and taken off the old action.
- reset the round, or quit

Press **Insert** again to go back to the game. Positions, sizes and the chosen map are saved.

## Hotkeys (default)

| Key | Action |
|---|---|
| F1–F7 | Evidence: EMF, Spirit Box, UV, Orbs, Writing, Freezing, DOTs (unknown, found, ruled out) |
| F8 | Tap on every ghost footstep |
| F9 | Speed filter: any, Slow, Normal, Fast, Tapped |
| F10 | LOS filter: any, speeds up in LOS, no speed-up |
| F11 | Smudge timer start/stop |
| Page Up | Hunt cooldown timer start/stop |
| Page Down | Evidence count: 3, Nightmare 2, Insanity 1, Apocalypse 0 |
| Pause | Hunt timer |
| Scroll Lock | Paranormal sound timer |
| End | Reset the round |
| Home | Hide/show all windows |
| Insert | Edit mode on/off |
| Delete | Ghosts window: comfort / compact view |
| - / + | Ghosts window: smaller / bigger (the =/+ key works without Shift) |

`map_next` / `map_prev` can be bound in `config.json` too.

## Config

`config.json` (created on first run) lets you rebind keys and set font size, opacity and the speed match tolerance. Delete its `panels` entry to reset window
positions. `python download_maps.py` re-fetches missing map images.

## Credits

Overlay by w1ndsurf ([github.com/windsurf-dev/Phasmophobia-Cheatsheet-Overlay](https://github.com/windsurf-dev/Phasmophobia-Cheatsheet-Overlay)). Ghost data, the footstep speed formula, LOS ramp and footstep sounds come from
the [Unofficial Phasmo Cheat Sheet](https://github.com/tybayn/phasmo-cheat-sheet) by Ty Bayn
(Zero-Network) and contributors. Map images by Fantismal (Zero-Network). The credits box next to the
edit-mode toolbar shows the same.

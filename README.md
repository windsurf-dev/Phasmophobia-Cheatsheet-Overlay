# Phasmo Overlay

Always-on-top ghost tracker windows for Phasmophobia, modelled on
[tybayn's Unofficial Phasmophobia Cheat Sheet](https://tybayn.github.io/phasmo-cheat-sheet/).
Everything runs on global hotkeys, so the game keeps focus.

**Set Phasmophobia to Borderless Windowed** (exclusive fullscreen hides overlays).

Start it with `Start Overlay.bat` (or `python overlay.py`).

## Windows

- **Ghosts**: evidence toggles and the remaining ghosts. With 8 or fewer left you see evidence, hunt
  sanity and speed; with 3 or fewer you also see their tells. Blue names match your tapped speed.
- **Footsteps**: tapped speed in m/s and bpm, plus the speed and LOS filters.
- **Timers**: smudge timer (Demon 60s, standard 90s, Spirit 180s) and hunt cooldown (25s, Demon 20s).
- **Map**: map images with breaker, exits, CCTV, locking doors and cursed objects marked.
  Map art by Fantismal / Zero-Network.

## Edit mode (Insert)

Press **Insert** and the overlay takes focus, so the game lets go of your mouse. Then you can:
- drag any window by its title bar
- hide a window with **—**, or show and hide windows from the toolbar at the top
- resize the map with **◢** and pick a map from the list
- click evidence, ghosts (to cross them out), filters and timers
- change the evidence count, reset the round, or quit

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
| End | Reset the round |
| Home | Hide/show all windows |
| Insert | Edit mode on/off |

`map_next` / `map_prev` can be bound in `config.json` too.

## Config

`config.json` (created on first run) lets you rebind keys and set font size, opacity, ghost speed %
for custom difficulties and the speed match tolerance. Delete its `panels` entry to reset window
positions. `python download_maps.py` re-fetches missing map images.

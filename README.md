# Phasmo Overlay

An always-on-top ghost tracker for Phasmophobia, modelled on
[tybayn's Unofficial Phasmophobia Cheat Sheet](https://tybayn.github.io/phasmo-cheat-sheet/).
Everything runs on global hotkeys, so the game keeps focus.

**Set Phasmophobia to Borderless Windowed** (exclusive fullscreen hides overlays).

Start it with `Start Overlay.bat` (or `python overlay.py`).

## Hotkeys (default)

| Key | Action |
|---|---|
| F1–F7 | Evidence: EMF, Spirit Box, UV, Orbs, Writing, Freezing, DOTs. Each press cycles unknown, found (green), ruled out (red). |
| F8 | Tap on every ghost footstep to get its speed in m/s. Taps reset after 5 s of silence. |
| F9 | Speed filter: any, Slow, Normal, Fast, Tapped (only ghosts that could produce the tapped speed, LOS speed-up included). |
| F10 | LOS filter: any, speeds up in line of sight, no speed-up. |
| F11 | Smudge timer start/stop (Demon 60 s, standard 90 s, Spirit 180 s). |
| Page Up | Hunt cooldown timer (25 s, Demon 20 s). |
| Page Down | Evidence count: 3, Nightmare 2, Insanity 1, Apocalypse 0. |
| End | Reset the round. |
| Home | Hide/show the overlay. |
| Insert | Edit mode: drag the window, click evidence or ghosts (to cross them out), ✕ to quit. |

Ghost names in **blue** match your tapped footstep speed. In 2/1-evidence modes, a ghost's
guaranteed evidence shows in gold. With 3 or fewer ghosts left, their tells are listed.

## Config

`config.json` (created on first run) lets you rebind keys and set opacity, position, font
size, the ghost speed % for custom difficulties, and the speed match tolerance.

Ghost data is in `ghosts.json`, scraped from the cheat sheet on 2026-12-28.

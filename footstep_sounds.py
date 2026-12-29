"""Ghost footsteps for the Tells window, using the cheat sheet site's footstep recordings.

download_footsteps.py fetches them into sounds/ as WAV. Clips are mixed here the way the site's
metronome plays them: one recording per step (picked at random from the sound type, never the same
one twice in a row) at the bpm for the ghost's speed, using the same bpm <-> m/s formula as the
tapper. The LOS clip copies the site's line-of-sight simulation: 2s at base speed, a steady ramp
up to the LOS top speed (13s, Aswang 8.5s), then 2s at top speed.
"""
import json
import os
import random
import tempfile
import wave

import numpy as np

try:
    import winsound
except ImportError:  # not on Windows
    winsound = None

APP_DIR = os.path.dirname(os.path.abspath(__file__))
SOUND_DIR = os.path.join(APP_DIR, "sounds")
SR = 44100
STEADY_SECONDS = 5.0  # same length the site plays a speed for

_samples = {}   # label -> [np.float32 arrays]
_slot = [0]


def _load():
    try:
        with open(os.path.join(SOUND_DIR, "footsteps.json"), encoding="utf-8") as f:
            types = json.load(f)
    except (OSError, ValueError):
        return []
    labels = []
    for t in types:
        clips = []
        for name in t["files"]:
            try:
                with wave.open(os.path.join(SOUND_DIR, name)) as w:
                    raw = w.readframes(w.getnframes())
                clips.append(np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768)
            except (OSError, wave.Error):
                pass
        if clips:
            _samples[t["label"]] = clips
            labels.append(t["label"])
    return labels


MATERIALS = _load()


def available():
    return bool(MATERIALS)


def speed_to_bpm(speed, percent=100):
    """Inverse of overlay.bpm_to_speed (the site's speedToBpm)."""
    s = speed * percent / 100.0
    return 60.0 * s / max(1e-6, 1.0 - 0.075 * s)


def _mix(times, material):
    clips = _samples.get(material) or next(iter(_samples.values()))
    end = times[-1] + max(len(c) for c in clips) / SR + 0.05 if times else 0.5
    out = np.zeros(int(end * SR) + 1, dtype=np.float32)
    prev = -1
    for t in times:
        i = random.randrange(len(clips))
        if len(clips) > 1 and i == prev:
            i = (i + 1) % len(clips)
        prev = i
        c = clips[i]
        a = int(t * SR)
        out[a:a + len(c)] += c[: len(out) - a]
    peak = np.abs(out).max()
    if peak > 0.98:
        out *= 0.98 / peak
    return (out * 32767).astype(np.int16)


def steady_times(bpm, seconds=STEADY_SECONDS):
    gap = 60.0 / max(1.0, bpm)
    return list(np.arange(0.05, seconds, gap))


def los_times(base_bpm, top_bpm, aswang=False):
    """Step times for the site's LOS simulation (tempo changes in 0.5s ticks)."""
    start, end, total = (4, 21, 25) if aswang else (4, 30, 34)
    inc = (top_bpm - base_bpm) / (end - start)

    def tempo(t):
        tick = int(t / 0.5)
        if tick <= start:
            return base_bpm
        return base_bpm + inc * min(tick - start, end - start)

    times, t = [], 0.05
    while t < total * 0.5:
        times.append(t)
        t += 60.0 / tempo(t)
    return times


def stop():
    if winsound:
        winsound.PlaySound(None, 0)


def play_times(times, material):
    """Play a mixed clip asynchronously; replaces whatever was playing."""
    if winsound is None or not _samples:
        return 0.0
    stop()
    pcm = _mix(times, material)
    _slot[0] ^= 1  # alternate files so we never rewrite the one still playing
    path = os.path.join(tempfile.gettempdir(), f"phasmo_overlay_steps_{_slot[0]}.wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    return len(pcm) / SR

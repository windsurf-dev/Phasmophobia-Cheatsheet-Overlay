"""Download the footstep recordings the cheat sheet site uses (hosted on zero-network.net) and
convert them to WAV in sounds/, so the overlay can mix them without an mp3 decoder.

Run once:  python download_footsteps.py   (needs: pip install miniaudio)
"""
import json
import os
import urllib.request

import miniaudio

APP_DIR = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(APP_DIR, "sounds")
BASE = "https://zero-network.net/phasmophobia/static/assets/"

# Sound types in the same order and grouping as the site's "Sound type" dropdown.
TYPES = [
    ("Default", ["footstep"]),
    ("Asphalt / Concrete", ["footstep_asphalt_2", "footstep_asphalt_3"]),
    ("Carpet", ["footstep_carpet_2", "footstep_carpet_3"]),
    ("Gravel / Grass", ["footstep_gravel", "footstep_gravel_2"]),
    ("Wood", ["footstep_wood_2", "footstep_wood_3"]),
    ("Metal Stairs", ["footstep_metal_stairs", "footstep_metal_stairs_2", "footstep_metal_stairs_3"]),
    ("Squishy", ["footstep_squishy", "footstep_squishy_2", "footstep_squishy_3"]),
    ("Krampus", ["footstep_krampus", "footstep_krampus_2", "footstep_krampus_3"]),
    ("Forest Spirit", ["footstep_forest_spirit", "footstep_forest_spirit_2"]),
    ("Vinyl / Tile", ["footstep_vinyl", "footstep_vinyl_2", "footstep_vinyl_3"]),
]


def main():
    os.makedirs(OUT, exist_ok=True)
    for _label, names in TYPES:
        for name in names:
            wav = os.path.join(OUT, name + ".wav")
            if os.path.exists(wav):
                continue
            req = urllib.request.Request(BASE + name + ".mp3", headers={"User-Agent": "Mozilla/5.0"})
            data = urllib.request.urlopen(req, timeout=30).read()
            snd = miniaudio.decode(data, output_format=miniaudio.SampleFormat.SIGNED16,
                                   nchannels=1, sample_rate=44100)
            miniaudio.wav_write_file(wav, snd)
            print(f"{name}: {len(data) // 1024} KB mp3 -> {snd.duration:.2f}s")
    with open(os.path.join(OUT, "footsteps.json"), "w", encoding="utf-8") as f:
        json.dump([{"label": l, "files": [n + ".wav" for n in ns]} for l, ns in TYPES], f, indent=1)
    print("done:", OUT)


if __name__ == "__main__":
    main()

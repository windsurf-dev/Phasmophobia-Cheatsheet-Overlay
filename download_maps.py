"""Download (or shrink) the map images listed in maps/maps.json.

Map images are by Fantismal (Zero-Network), as credited on the cheat sheet.
They're stored at 2560px wide so the overlay can load and scale them quickly.
Run:  python download_maps.py          (fetches missing maps, shrinks big ones)
      python download_maps.py --force  (re-downloads everything)
"""
import json
import os
import sys
import urllib.request

from PIL import Image

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "maps")
MAX_W = 2560


def main(force=False):
    with open(os.path.join(HERE, "maps.json"), encoding="utf-8") as f:
        maps = json.load(f)
    for m in maps:
        path = os.path.join(HERE, m["id"] + ".png")
        if force or not os.path.exists(path):
            req = urllib.request.Request(m["url"], headers={"User-Agent": "Mozilla/5.0",
                                                            "Referer": "https://tybayn.github.io/"})
            with urllib.request.urlopen(req, timeout=60) as r, open(path, "wb") as out:
                out.write(r.read())
            print("downloaded", m["id"])
        with Image.open(path) as im:
            if im.width <= MAX_W:
                continue
            h = round(im.height * MAX_W / im.width)
            small = im.convert("RGB").resize((MAX_W, h), Image.LANCZOS)
        small.save(path, optimize=True)
        print("resized", m["id"], f"-> {MAX_W}x{h}")


if __name__ == "__main__":
    main("--force" in sys.argv)

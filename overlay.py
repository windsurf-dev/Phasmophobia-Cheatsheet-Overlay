"""Phasmo Overlay - always-on-top ghost tracker windows driven by global hotkeys.

Modelled on tybayn's Unofficial Phasmophobia Cheat Sheet. Separate windows for
ghosts/evidence, footsteps, timers and maps. Press Insert to enter edit mode:
the game releases the mouse and you can drag, resize, hide or show windows.

Run the game in Borderless Windowed mode so the overlay can draw on top.
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import queue
import re
import sys
import time
import webbrowser
import tkinter as tk
import tkinter.font as tkfont

import footstep_sounds as steps

try:
    import keyboard
except ImportError:
    print("Missing dependency: run  python -m pip install keyboard pillow")
    sys.exit(1)
try:
    from PIL import Image, ImageTk
except ImportError:
    Image = ImageTk = None
try:
    import mouse  # side / middle mouse buttons as hotkeys
except ImportError:
    mouse = None

# Mouse buttons that can be bound (left/right stay free for the game and the overlay).
MOUSE_NAMES = {"middle": "mouse 3", "x": "mouse 4", "x2": "mouse 5"}

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
GHOSTS_PATH = os.path.join(APP_DIR, "ghosts.json")
MAPS_DIR = os.path.join(APP_DIR, "maps")

EVIDENCE = ["EMF 5", "Spirit Box", "Ultraviolet", "Ghost Orbs", "Writing", "Freezing", "DOTs"]
SHORT = {"EMF 5": "EMF", "Spirit Box": "BOX", "Ultraviolet": "UV", "Ghost Orbs": "ORBS",
         "Writing": "WRIT", "Freezing": "FRZ", "DOTs": "DOTS"}
CHEAT_SHEET_REPO = "https://github.com/tybayn/phasmo-cheat-sheet"
OVERLAY_REPO = "https://github.com/windsurf-dev/Phasmophobia-Cheatsheet-Overlay"
BASE_SPEED = 1.7
LOS_MULT = 1.65
UNKNOWN, FOUND, RULED_OUT = 0, 1, 2
SPEED_FILTERS = [None, "Slow", "Normal", "Fast", "Tapped"]
LOS_FILTERS = [None, True, False]
MODE_NAMES = {3: "NORMAL (3)", 2: "NIGHTMARE (2)", 1: "INSANITY (1)", 0: "APOCALYPSE (0)"}
PANEL_TITLES = {"ghosts": "GHOSTS", "footsteps": "FOOTSTEPS", "timers": "TIMERS", "map": "MAP"}

DEFAULT_CONFIG = {
    "hotkeys": {
        "evidence": ["f1", "f2", "f3", "f4", "f5", "f6", "f7"],
        "tap": "f8",
        "speed_filter": "f9",
        "los_filter": "f10",
        "smudge_timer": "f11",
        "cooldown_timer": "page up",
        "hunt_timer": "pause",
        "sound_timer": "scroll lock",
        "evidence_count": "page down",
        "reset": "end",
        "toggle_visible": "home",
        "edit_mode": "insert",
        "map_next": "",
        "map_prev": "",
        "ghost_view": "delete",
        "ghost_smaller": "-",
        "ghost_bigger": "+",
    },
    "ghost_view": "comfort",
    "evidence_count": 3,
    "ghost_speed_percent": 100,
    "speed_tolerance": 0.1,
    "opacity": 0.92,
    "map_opacity": 0.95,
    "font_size": 13,
    "ghost_list_chars": 52,
    "detail_threshold": 8,
    "selected_map": "tanglewood",
    "panels": {},  # filled with per-window position / size / visibility
}

BG = "#101317"
BG2 = "#1a1f26"
BORDER = "#2f3742"
FG = "#d3d7dd"
DIM = "#6b727c"
GREEN = "#4cd964"
RED = "#ff5c5c"
ACCENT = "#9ae0f7"
GOLD = "#f2c94c"


# --------------------------------------------------------------------------- #
# Config / data
# --------------------------------------------------------------------------- #
def default_panels(sw, sh):
    # "auto" panels are placed by App._auto_layout once their real size is known.
    mw, mh = int(sw * 0.36), int(sw * 0.36 * 0.6)
    return {
        "ghosts": {"x": 20, "y": 20, "visible": True},
        "footsteps": {"x": sw - 460, "y": 20, "visible": True, "auto": True},
        "timers": {"x": sw - 460, "y": 300, "visible": True, "auto": True},
        "map": {"x": sw - mw - 20, "y": sh - mh - 70, "w": mw, "h": mh, "visible": True},
        "toolbar": {"x": sw // 2 - 400, "y": 10, "visible": True, "auto": True},
        "controls": {"x": sw // 2 - 250, "y": 140, "visible": True, "auto": True},
        "tells": {"x": sw // 2 - 520, "y": 120, "visible": True, "scale": 1.25},
    }


def load_config(sw, sh):
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    cfg["panels"] = default_panels(sw, sh)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                user = json.load(f)
            hk = user.pop("hotkeys", {})
            panels = user.pop("panels", {})
            for k in ("x", "y", "width_chars"):  # settings from the single-window version
                user.pop(k, None)
            if user.get("font_size", 13) < 13:
                user["font_size"] = 13
            cfg.update(user)
            cfg["hotkeys"].update(hk)
            for k, v in panels.items():
                cfg["panels"].setdefault(k, {}).update(v)
        except (OSError, ValueError) as e:
            print(f"Could not read config.json ({e}); using defaults")
    save_config(cfg)
    return cfg


def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


def parse_speed(text):
    values = [float(v) for v in re.findall(r"(\d+(?:\.\d+)?)\s*m/s", text)]
    return ("range" if "-" in text else "set"), values


def load_ghosts():
    with open(GHOSTS_PATH, encoding="utf-8") as f:
        ghosts = json.load(f)
    for g in ghosts:
        g["speed_kind"], g["speeds"] = parse_speed(g["speed"])
        if g["name"] == "The Mimic":
            g["nightmare_evidence"] = "Ghost Orbs"
    return ghosts


def load_maps():
    path = os.path.join(MAPS_DIR, "maps.json")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        maps = json.load(f)
    return [m for m in maps if os.path.exists(os.path.join(MAPS_DIR, m["id"] + ".png"))]


# --------------------------------------------------------------------------- #
# Filtering (ported from the cheat sheet's filter logic)
# --------------------------------------------------------------------------- #
def evidence_keeps(g, found, ruled, n):
    ev = g["evidence"]
    nm = g.get("nightmare_evidence") or ""
    mimic = g["name"] == "The Mimic"
    big = len(ev) > 3

    if n >= 3:
        return all(e in ev for e in found) and not any(e in ev for e in ruled)

    if n == 0:
        if found and not mimic:
            return False
        if ruled and mimic:
            return False
        return True

    threshold = n if big else n - 1
    if len(found) == n + 1 and not mimic:
        return False
    if found:
        missing = [x for x in ev if x not in found]
        if len(found) > threshold and nm in missing:
            return False
        if any(e not in ev for e in found):
            return False
    if nm and nm in ruled:
        return False
    if len(ruled) > 1 and len([x for x in ev if x not in ruled]) <= threshold:
        return False
    return True


def speed_categories(g):
    if g["name"] == "The Mimic":
        return {"Slow", "Normal", "Fast"}
    sp = g["speeds"]
    cats = set()
    if any(s < BASE_SPEED for s in sp):
        cats.add("Slow")
    if any(s > BASE_SPEED for s in sp):
        cats.add("Fast")
    if g["speed_kind"] == "range" and len(sp) >= 2 and sp[0] <= BASE_SPEED <= sp[1]:
        cats.add("Normal")
    elif any(abs(s - BASE_SPEED) < 1e-6 for s in sp):
        cats.add("Normal")
    return cats


def speed_matches(g, ms, tol, ghosts=()):
    """Can ghost g move at ms m/s? The Mimic copies other ghosts, so it matches only when one of
    them does (pass the full ghost list as `ghosts`)."""
    if g["name"] == "The Mimic":
        return any(speed_matches(x, ms, tol) for x in ghosts if x["name"] != "The Mimic")
    sp = g["speeds"]
    if not g["has_los"]:
        top = None
    elif any(LOS_CAPPED.search(t) for t in g["tells"]) and BASE_SPEED in sp:
        top = BASE_SPEED * LOS_MULT  # LOS speed-up only from its normal 1.7 m/s
    else:
        top = None
    if g["speed_kind"] == "range" and len(sp) >= 2:
        hi = sp[1] * LOS_MULT if (g["has_los"] and top is None) else max(sp[1], top or 0)
        spans = [(sp[0], hi)]
    elif g["has_los"] and top is None:
        spans = [(v, v * LOS_MULT) for v in sp]
    else:
        spans = [(v, v) for v in sp] + ([(BASE_SPEED, top)] if top else [])
    return any(lo - tol <= ms <= hi + tol for lo, hi in spans)


SPEED_TELL = re.compile(r"m/s|speed|faster (in|when)|slow(er)? (down|back)", re.I)
LOS_CAPPED = re.compile(r"not applied|no longer applied", re.I)


SPEED_SHOWN = [1.0]  # ghost speed % / 100: every speed shown on screen is multiplied by this


def shown(v):
    """A base ghost speed as it really is at the current ghost speed %."""
    return round(v * SPEED_SHOWN[0] + 1e-9, 2)


def _fmt(v):
    return f"{shown(v):g}"


def speed_details(g):
    """Card text for a ghost's speed: (base speed, LOS line, classes, speed-related tells)."""
    tells = [t for t in g["tells"] if SPEED_TELL.search(t)
             and t.strip().lower() != "does not speed up in line-of-sight"]
    if g["name"] == "The Mimic":
        return "Copies the mimicked ghost", "LOS: same as mimicked ghost", "slow / normal / fast", tells
    sp = g["speeds"]
    if g["speed_kind"] == "range" and len(sp) >= 2:
        base = f"{_fmt(sp[0])} – {_fmt(sp[1])} m/s"
    else:
        base = " | ".join(_fmt(v) for v in dict.fromkeys(sp)) + " m/s"
    if not g["has_los"]:
        los = "No LOS speed-up"
    else:
        # Ghosts whose boosted speed skips LOS speed-up only accelerate from 1.7.
        top_base = BASE_SPEED if (any(LOS_CAPPED.search(t) for t in g["tells"]) and BASE_SPEED in sp) else max(sp)
        los = f"LOS ×{LOS_MULT}: up to {shown(top_base * LOS_MULT):.2f} m/s"
    order = ["Slow", "Normal", "Fast"]
    classes = " / ".join(c.lower() for c in order if c in speed_categories(g))
    return base, los, classes, tells


def bpm_to_speed(bpm, percent=100):
    return bpm / ((percent / 100.0) * (60 + bpm * 0.075))


# --------------------------------------------------------------------------- #
# Win32 helpers
# --------------------------------------------------------------------------- #
user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x20
WS_EX_TOOLWINDOW = 0x80
WS_EX_LAYERED = 0x80000
WS_EX_NOACTIVATE = 0x08000000
HWND_TOPMOST = -1
SWP_FLAGS = 0x0001 | 0x0002 | 0x0010  # NOSIZE | NOMOVE | NOACTIVATE

user32.GetWindowLongW.restype = ctypes.c_long
user32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
user32.SetWindowLongW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_long]
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_uint]
user32.GetForegroundWindow.restype = wt.HWND
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.c_void_p]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.BringWindowToTop.argtypes = [wt.HWND]
user32.IsWindow.argtypes = [wt.HWND]
user32.ClipCursor.argtypes = [ctypes.c_void_p]

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except (AttributeError, OSError):
    pass


def force_foreground(hwnd):
    """Give a window keyboard focus even when another app (the game) has it."""
    if not hwnd or not user32.IsWindow(hwnd):
        return
    fg = user32.GetForegroundWindow()
    me = kernel32.GetCurrentThreadId()
    other = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    if other and other != me:
        user32.AttachThreadInput(other, me, True)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    if other and other != me:
        user32.AttachThreadInput(other, me, False)


# --------------------------------------------------------------------------- #
# Window base
class FontSet:
    """A window's fonts. Changing the base size resizes every widget using them."""
    SPEC = {  # name: (size offset from base, weight, overstrike, minimum size)
        "tiny": (-4, "normal", 0, 5), "note": (-3, "normal", 0, 5), "small": (-2, "normal", 0, 5),
        "small_bold": (-2, "bold", 0, 5), "small_strike": (-2, "normal", 1, 5),
        "speed": (-3, "normal", 0, 7),
        "norm": (0, "normal", 0, 6), "bold": (0, "bold", 0, 6), "strike": (0, "normal", 1, 6),
        "title": (1, "bold", 0, 6), "big": (7, "bold", 0, 8), "huge": (20, "bold", 0, 10),
    }

    def __init__(self, base):
        self.base = base
        for name, (off, weight, strike, lo) in self.SPEC.items():
            setattr(self, name, tkfont.Font(family="Segoe UI", size=max(base + off, lo),
                                            weight=weight, overstrike=strike))

    def set_base(self, base):
        self.base = base
        for name, (off, _w, _s, lo) in self.SPEC.items():
            getattr(self, name).configure(size=max(base + off, lo))


MIN_SCALE, MAX_SCALE = 0.35, 2.5
GRIP_PX = 22
WHITE = "#f4f6f8"
GHOST_MIN_SCALE = 0.6  # smallest Ghosts text size (smaller steps hardly changed anything)
TINY_SCALE = 0.6  # below this (the old minimum) comfort cards drop the LOS speed number


# --------------------------------------------------------------------------- #
class Panel:
    resizable = False   # True: free width/height (map). Otherwise the grip scales the window.
    anchor_right = False  # True: the right edge stays put (gap to the screen's right edge is kept)

    def __init__(self, app, key, title):
        self.app = app
        self.key = key
        pc = app.cfg["panels"][key]
        self.scale = min(MAX_SCALE, max(MIN_SCALE, float(pc.get("scale", 1.0))))
        self.f = FontSet(round(app.base_font * self.scale))
        self.has_grip = self.resizable or key != "toolbar"
        w = self.win = tk.Toplevel(app.root)
        w.withdraw()
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=BORDER)
        geo = f"+{int(pc['x'])}+{int(pc['y'])}"
        if self.resizable:
            geo = f"{int(pc.get('w', 800))}x{int(pc.get('h', 500))}" + geo
        w.geometry(geo)

        self.frame = tk.Frame(w, bg=BG, padx=12, pady=8)
        self.frame.pack(fill="both", expand=True, padx=1, pady=1)

        bar = self.bar = tk.Frame(self.frame, bg=BG)
        bar.pack(fill="x")
        self.title = tk.Label(bar, text=title, bg=BG, fg=ACCENT, font=self.f.title)
        self.title.pack(side="left")
        self.subtitle = tk.Label(bar, text="", bg=BG, fg=DIM, font=self.f.small)
        self.subtitle.pack(side="left", padx=(10, 0))
        self.hide_btn = tk.Label(bar, text=" — ", bg=BG2, fg=FG, font=self.f.bold, cursor="hand2")
        self.hide_btn.bind("<Button-1>", lambda _e: app.set_panel_visible(self.key, False))
        for wid in (bar, self.title, self.subtitle):
            wid.bind("<ButtonPress-1>", self._drag_start)
            wid.bind("<B1-Motion>", self._drag_move)
            wid.bind("<ButtonRelease-1>", self._drag_end)

        self.body = tk.Frame(self.frame, bg=BG)
        self.body.pack(fill="both", expand=True)

        if self.has_grip:
            self._grip_font = tkfont.Font(family="Segoe UI", size=app.base_font + 5, weight="bold")
            # Resize handle: a white elbow in its own little window just outside the corner.
            gw = self.grip_win = tk.Toplevel(app.root)
            gw.withdraw()
            gw.overrideredirect(True)
            gw.attributes("-topmost", True)
            gw.configure(bg="#010101")
            gw.attributes("-transparentcolor", "#010101")
            self.grip = tk.Canvas(gw, width=GRIP_PX, height=GRIP_PX, bg="#010101", highlightthickness=0,
                                  bd=0, cursor="size_nw_se")
            self.grip.pack()
            self._draw_grip(WHITE)
            self.grip.bind("<Enter>", lambda _e: self._draw_grip(GOLD))
            self.grip.bind("<Leave>", lambda _e: self._draw_grip(WHITE))
            self.win.bind("<Configure>", lambda _e: self._place_grip(), add="+")
            self.grip.bind("<ButtonPress-1>", self._resize_start)
            self.grip.bind("<B1-Motion>", self._resize_move)
            self.grip.bind("<ButtonRelease-1>", self._resize_end)

        self.build()
        if self.anchor_right:
            self.right_gap = int(pc.get("right", 20))
            self._last_w = None
            w.bind("<Configure>", self._keep_right, add="+")
        w.update_idletasks()
        self.hwnd = int(w.wm_frame(), 16)
        self.shown = False

    def build(self):
        pass

    def render(self):
        pass

    # visibility / style
    def show(self):
        self.win.deiconify()
        self.win.update_idletasks()
        self._keep_on_screen()
        if self.anchor_right:
            self._keep_right()
        self.hwnd = int(self.win.wm_frame(), 16)
        self.apply_style()
        self.shown = True

    def hide(self):
        self.win.withdraw()
        if self.has_grip:
            self.grip_win.withdraw()
        self.shown = False

    def apply_style(self):
        edit = self.app.edit_mode
        style = user32.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        style |= WS_EX_LAYERED | WS_EX_TOOLWINDOW
        if edit:
            style &= ~(WS_EX_TRANSPARENT | WS_EX_NOACTIVATE)
        else:
            style |= WS_EX_TRANSPARENT | WS_EX_NOACTIVATE
        user32.SetWindowLongW(self.hwnd, GWL_EXSTYLE, style)
        self.win.attributes("-alpha", self.app.opacity_for(self.key))
        if edit:
            self.frame.configure(highlightthickness=0)
            self.win.configure(bg=GOLD)
            if self.key != "toolbar":
                self.hide_btn.pack(side="right")
            if self.has_grip and self.win.winfo_ismapped():
                self._place_grip()
                self.grip_win.deiconify()
                self.grip_hwnd = int(self.grip_win.wm_frame(), 16)
                user32.SetWindowPos(self.grip_hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_FLAGS)
        else:
            self.win.configure(bg=BORDER)
            self.hide_btn.pack_forget()
            if self.has_grip:
                self.grip_win.withdraw()

    def _draw_grip(self, color):
        c = self.grip
        c.delete("all")
        n, w = GRIP_PX - 3, 3
        c.create_line(2, n, n, n, n, 2, fill=color, width=w, capstyle="round", joinstyle="round")

    def _place_grip(self):
        if self.has_grip:
            w = self.win
            x = w.winfo_rootx() + w.winfo_width() - GRIP_PX + 7
            y = w.winfo_rooty() + w.winfo_height() - GRIP_PX + 7
            self.grip_win.geometry(f"{GRIP_PX}x{GRIP_PX}+{x}+{y}")

    def keep_on_top(self):
        if self.shown:
            user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_FLAGS)
            if self.has_grip and self.app.edit_mode:
                user32.SetWindowPos(int(self.grip_win.wm_frame(), 16), HWND_TOPMOST, 0, 0, 0, 0, SWP_FLAGS)

    # dragging / resizing (only possible in edit mode: otherwise click-through)
    def _drag_start(self, e):
        self._drag = (e.x_root - self.win.winfo_x(), e.y_root - self.win.winfo_y())

    def _drag_move(self, e):
        if self.app.edit_mode and getattr(self, "_drag", None):
            dx, dy = self._drag
            self.win.geometry(f"+{e.x_root - dx}+{e.y_root - dy}")
            self._moved = True

    # Resizing: while the button is held only a light outline follows the mouse; the real
    # resize (fonts, layout, map image) happens once, on release.
    def _resize_start(self, e):
        if not self.app.edit_mode:
            return
        w0, h0 = self.win.winfo_width(), self.win.winfo_height()
        self._resize = (e.x_root, e.y_root, w0, h0, self.scale)
        self._pending = (w0, h0, self.scale)
        pv = self._preview = tk.Toplevel(self.win)
        pv.overrideredirect(True)
        pv.attributes("-topmost", True)
        pv.attributes("-alpha", 0.35)
        pv.configure(bg=GOLD)
        inner = tk.Frame(pv, bg="#1d2228")
        inner.pack(fill="both", expand=True, padx=3, pady=3)
        self._preview_label = tk.Label(inner, text="", bg="#1d2228", fg=GOLD, font=self._grip_font)
        self._preview_label.place(relx=0.5, rely=0.5, anchor="center")
        pv.geometry(f"{w0}x{h0}+{self.win.winfo_x()}+{self.win.winfo_y()}")

    def _resize_move(self, e):
        if not (self.app.edit_mode and getattr(self, "_resize", None)):
            return
        x0, y0, w0, h0, s0 = self._resize
        if self.resizable:
            w = max(320, w0 + e.x_root - x0)
            h = max(220, h0 + e.y_root - y0)
            self._pending = (w, h, s0)
            label = f"{w} × {h}"
        else:
            # Scale by whichever direction changed more, relative to the start size (grow or shrink).
            rw = (w0 + e.x_root - x0) / max(w0, 1)
            rh = (h0 + e.y_root - y0) / max(h0, 1)
            ratio = rw if abs(rw - 1) >= abs(rh - 1) else rh
            scale = min(MAX_SCALE, max(MIN_SCALE, s0 * ratio))
            r = scale / s0
            w, h = int(w0 * r), int(h0 * r)
            self._pending = (w, h, scale)
            label = f"{scale * 100:.0f}%"
        self._preview.geometry(f"{w}x{h}+{self.win.winfo_x()}+{self.win.winfo_y()}")
        gx, gy = self.win.winfo_rootx() + w - GRIP_PX + 7, self.win.winfo_rooty() + h - GRIP_PX + 7
        self.grip_win.geometry(f"+{gx}+{gy}")  # the handle follows the outline
        self._preview_label.config(text=label)

    def _resize_end(self, e):
        if getattr(self, "_preview", None) is not None:
            self._preview.destroy()
            self._preview = None
        if getattr(self, "_resize", None) and self.app.edit_mode:
            w, h, scale = self._pending
            if self.resizable:
                self.win.geometry(f"{w}x{h}")
                self.on_resized(w, h)
                self._keep_on_screen()
            else:
                self.set_scale(scale)
        self._drag_end(e)

    def set_scale(self, scale):
        scale = min(MAX_SCALE, max(MIN_SCALE, scale))
        base = round(self.app.base_font * scale)
        self.scale = scale
        if base != self.f.base:
            self.f.set_base(base)
            self.on_rescale()
            self.render()
            self._keep_on_screen()

    def _keep_on_screen(self):
        w = self.win
        w.update_idletasks()
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        x = min(w.winfo_x(), max(0, sw - w.winfo_width()))
        y = min(w.winfo_y(), max(0, sh - w.winfo_height()))
        if (x, y) != (w.winfo_x(), w.winfo_y()):
            w.geometry(f"+{x}+{y}")

    def on_rescale(self):
        pass

    def on_resized(self, w, h):
        pass

    def _keep_right(self, e=None):
        """Right-anchored windows grow and shrink to the left."""
        if e is not None and e.widget is not self.win:
            return
        w = self.win
        width = w.winfo_width()
        if width <= 1 or getattr(self, "_drag", None):
            return
        x = w.winfo_screenwidth() - self.right_gap - width
        if x != w.winfo_x():
            w.geometry(f"+{x}+{w.winfo_y()}")

    def saved_size(self):
        return self.win.winfo_width(), self.win.winfo_height()

    def _drag_end(self, _e):
        pc = self.app.cfg["panels"][self.key]
        self.win.update_idletasks()
        pc["x"], pc["y"] = self.win.winfo_x(), self.win.winfo_y()
        if self.anchor_right:
            if getattr(self, "_moved", False):  # only a real drag changes the gap to the edge
                self.right_gap = max(0, self.win.winfo_screenwidth() - self.win.winfo_x() - self.win.winfo_width())
                pc["right"] = self.right_gap
            self._drag = None
            self._keep_right()  # dragged past the edge: snap back flush
            pc["x"] = self.win.winfo_x()
        self._moved = False
        if self.resizable:
            pc["w"], pc["h"] = self.saved_size()
        if self.has_grip and self.key != "map":
            pc["scale"] = round(self.scale, 3)
        save_config(self.app.cfg)
        self._drag = self._resize = None

    def clickable(self, widget, action):
        widget.bind("<Button-1>", lambda _e: self.app.click(action))


# --------------------------------------------------------------------------- #
# Ghosts / evidence window
# --------------------------------------------------------------------------- #
class Dropdown:
    """A dropdown list in its own always-on-top window. tk.Menu popups open underneath the
    overlay's topmost windows, so this replaces them. Closes on pick, Esc, or a click elsewhere."""

    def __init__(self, owner, button, options_fn, on_pick, font):
        self.owner = owner          # Panel that owns the button
        self.button = button
        self.options_fn = options_fn  # -> [(label, value, is_current)]
        self.on_pick = on_pick
        self.font = font
        self.pop = None
        button.bind("<Button-1>", lambda _e: self.toggle())

    def toggle(self):
        if self.pop:
            self.close()
        elif self.owner.app.edit_mode:
            self.open()

    def open(self):
        b = self.button
        pop = self.pop = tk.Toplevel(self.owner.win)
        pop.overrideredirect(True)
        pop.attributes("-topmost", True)
        pop.configure(bg=ACCENT)
        inner = tk.Frame(pop, bg=BG2)
        inner.pack(fill="both", expand=True, padx=1, pady=1)
        for label, value, current in self.options_fn():
            row = tk.Label(inner, text=label, bg="#24435a" if current else BG2,
                           fg=ACCENT if current else FG, font=self.font, anchor="w", padx=10, pady=3,
                           cursor="hand2")
            row.pack(fill="x")
            row.bind("<Enter>", lambda _e, r=row, c=current: r.config(bg="#2c4a5a"))
            row.bind("<Leave>", lambda _e, r=row, c=current: r.config(bg="#24435a" if c else BG2))
            row.bind("<ButtonRelease-1>", lambda _e, v=value: self._pick(v))
        pop.update_idletasks()
        w = max(pop.winfo_reqwidth(), b.winfo_width())
        h = pop.winfo_reqheight()
        x, y = b.winfo_rootx(), b.winfo_rooty() + b.winfo_height() + 2
        sh = pop.winfo_screenheight()
        if y + h > sh - 10:  # no room below: open upwards
            y = b.winfo_rooty() - h - 2
        pop.geometry(f"{w}x{h}+{x}+{y}")
        self.raise_top()
        pop.bind("<Escape>", lambda _e: self.close())
        pop.bind("<ButtonPress-1>", self._maybe_close, add="+")
        pop.grab_set()   # clicks anywhere else in the overlay come here first
        pop.focus_force()

    def raise_top(self):
        if self.pop:
            hwnd = int(self.pop.wm_frame(), 16)
            user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_FLAGS)
            self.pop.lift()

    def _maybe_close(self, e):
        p = self.pop
        if p and not (0 <= e.x_root - p.winfo_rootx() < p.winfo_width()
                      and 0 <= e.y_root - p.winfo_rooty() < p.winfo_height()):
            self.close()

    def _pick(self, value):
        self.close()
        self.on_pick(value)

    def close(self):
        if self.pop:
            try:
                self.pop.grab_release()
                self.pop.destroy()
            except tk.TclError:
                pass
            self.pop = None


class GhostCard:
    """One ghost in the Ghosts window grid: three short lines, the same on every card.
        Name             hunt 50%
        EMF UV FRZ       -  (NO LOS if it never speeds up in line of sight)
        1.7 | 2.5 m/s    normal·fast
    """

    def __init__(self, panel, parent, g):
        app = self.app = panel.app
        self.f = panel.f
        self.g = g
        base, _los, classes, _tells = speed_details(g)
        prof_los = None
        if g["has_los"] and g["name"] != "The Mimic":
            capped = any(LOS_CAPPED.search(t) for t in g["tells"]) and BASE_SPEED in g["speeds"]
            prof_los = shown((BASE_SPEED if capped else max(g["speeds"])) * LOS_MULT)
        if g["name"] == "The Mimic":
            base, los_text, classes = "copies ghost", "+ORBS", "varies"
        elif prof_los:
            los_text = f"LOS {prof_los:.2f}"
        else:
            los_text = "No LOS"
        # Short form for the extra-small sizes.
        self.los_texts = (los_text, "-" if prof_los else ("NO LOS" if g["name"] != "The Mimic" else los_text))
        self.panel = panel
        classes = classes.replace(" / ", "·")
        base = base.replace(" | ", "/")

        f = self.frame = tk.Frame(parent, bg=BG2, padx=6, pady=4, highlightthickness=1,
                                  highlightbackground=BG2)
        f.grid_columnconfigure(0, weight=1)

        def cell(text, fg, font, row, col):
            lbl = tk.Label(f, text=text, bg=BG2, fg=fg, font=font, anchor="w" if col == 0 else "e")
            lbl.grid(row=row, column=col, sticky="w" if col == 0 else "e", padx=(0, 8) if col == 0 else 0)
            return lbl

        self.name = cell(g["name"], FG, self.f.bold, 0, 0)
        self.hunt = cell(hunt_text(g), DIM, self.f.note, 0, 1)

        self.ev_row = tk.Frame(f, bg=BG2)
        self.ev_row.grid(row=1, column=0, sticky="w")
        self.ev = {}
        for e in g["evidence"]:
            if g["name"] == "The Mimic" and e == "Ghost Orbs":
                continue  # shown as +ORBS on the right
            lbl = tk.Label(self.ev_row, text=SHORT[e], bg=BG2, fg=DIM, font=self.f.note)
            lbl.pack(side="left", padx=(0, 5))
            self.ev[e] = lbl
        self.los = cell(los_text, ACCENT if prof_los else DIM, self.f.note, 1, 1)
        self.los_colors = (ACCENT if prof_los else DIM,
                           DIM if prof_los or g["name"] == "The Mimic" else ACCENT)
        self.speed = cell(base, FG, self.f.speed, 2, 0)
        self.cls = cell(classes, DIM, self.f.note, 2, 1)
        self.lines = [self.hunt, self.ev_row, self.los, self.speed, self.cls]

        for wdg in self._all(f):
            wdg.bind("<Button-1>", lambda _e, n=g["name"]: app.click(("ghost", n)))

    def set_wrap(self, px):
        pass  # cards size to their text

    def _all(self, w):
        yield w
        for child in w.winfo_children():
            yield from self._all(child)

    def update(self, found, ruled, struck):
        app = self.app
        match = app.speed_match(self.g) and not struck
        self.name.config(fg=DIM if struck else (ACCENT if match else FG),
                         font=self.f.strike if struck else self.f.bold)
        self.frame.config(highlightbackground=ACCENT if match else BG2)
        tiny = 1 if self.panel.scale < TINY_SCALE - 1e-9 else 0
        self.los.config(text=self.los_texts[tiny], fg=self.los_colors[tiny])
        for e, lbl in self.ev.items():
            lbl.config(fg=GREEN if e in found else RED if e in ruled else DIM)
        # Crossed-out ghosts collapse to just their name.
        want = not struck
        if want != getattr(self, "_expanded", None):
            for w in self.lines:
                if want:
                    w.grid()
                else:
                    w.grid_remove()
            self._expanded = want


def hunt_text(g):
    """'hunt 40/60/100%': one % sign instead of one per value."""
    vals = [v.rstrip("%") for v in g["hunt_sanity"]]
    return f"hunt {'/'.join(vals)}%"


def compact_texts(g):
    """(speed, LOS, LOS colour) strings for a compact row."""
    base, _los, _classes, _tells = speed_details(g)
    speed = base.replace(" m/s", "").replace(" | ", "/").replace(" – ", "–") + " m/s"
    if g["name"] == "The Mimic":
        return "+ORBS", "LOS?", DIM
    if g["has_los"]:
        return speed, "-", DIM          # the usual case: speeds up in line of sight
    return speed, "NO LOS", ACCENT


class CompactRow:
    """Compact view: one line per ghost. Column widths come from GhostPanel.compact_cols(), so
    the columns line up across every row.
        Name   EMF  UV  FRZ   1.7/2.5   -   (NO LOS if it never speeds up in line of sight)
    The Mimic's extra Ghost Orbs shows as +ORBS in the speed column."""

    def __init__(self, panel, parent, g):
        app = self.app = panel.app
        self.panel = panel
        self.f = panel.f
        self.g = g
        speed, los, los_fg = compact_texts(g)
        f = self.frame = tk.Frame(parent, bg=BG2, padx=6, pady=1, highlightthickness=1,
                                  highlightbackground=BG2)
        self.name = tk.Label(f, text=g["name"], bg=BG2, fg=FG, font=self.f.small_bold, anchor="w")
        self.name.grid(row=0, column=0, sticky="w")
        self.ev = {}
        evs = [e for e in g["evidence"] if not (g["name"] == "The Mimic" and e == "Ghost Orbs")]
        for i, e in enumerate(evs[:3]):
            lbl = tk.Label(f, text=SHORT[e], bg=BG2, fg=DIM, font=self.f.note, anchor="w")
            lbl.grid(row=0, column=1 + i, sticky="w")
            self.ev[e] = lbl
        self.speed = tk.Label(f, text=speed, bg=BG2, fg=FG, font=self.f.speed, anchor="w")
        self.speed.grid(row=0, column=4, sticky="w", padx=(4, 0))
        self.los = tk.Label(f, text=los, bg=BG2, fg=los_fg, font=self.f.note, anchor="e")
        self.los.grid(row=0, column=5, sticky="e")
        self.set_wrap(None)
        for wdg in [f] + f.winfo_children():
            wdg.bind("<Button-1>", lambda _e, n=g["name"]: app.click(("ghost", n)))

    def set_wrap(self, _px):
        no_ev = self.panel.compact_no_evidence
        for i, px in enumerate(self.panel.ccols):
            self.frame.grid_columnconfigure(i, minsize=0 if (no_ev and 1 <= i <= 3) else px)
        for lbl in self.ev.values():
            if no_ev:
                lbl.grid_remove()
            else:
                lbl.grid()

    def update(self, found, ruled, struck):
        app = self.app
        match = app.speed_match(self.g) and not struck
        self.name.config(fg=DIM if struck else (ACCENT if match else FG),
                         font=self.f.small_strike if struck else self.f.small_bold)
        self.frame.config(highlightbackground=ACCENT if match else BG2)
        for e, lbl in self.ev.items():
            lbl.config(fg=GREEN if e in found else RED if e in ruled else DIM)
        self.speed.config(fg=DIM if struck else FG)


class GhostPanel(Panel):
    """The grip sets the window's width and maximum height; ghosts reflow into as many columns
    as fit the width. The window shrinks to its contents when fewer ghosts are left. A- / A+ in
    the title bar (edit mode) change the text size."""
    resizable = True

    def build(self):
        app = self.app
        pc = app.cfg["panels"][self.key]
        self.max_w, self.max_h = pc.get("w"), pc.get("h")   # None until first sized
        if self.scale < GHOST_MIN_SCALE:  # saved from when smaller sizes were allowed
            self.scale = GHOST_MIN_SCALE
            self.f.set_base(round(app.base_font * self.scale))
        self._card_size = None
        # Evidence-mode dropdown next to the title (edit mode only).
        self.mode_btn = tk.Label(self.bar, text="", bg=BG2, fg=GOLD, font=self.f.bold, padx=8, pady=1,
                                 cursor="hand2")
        self.mode_menu = Dropdown(
            self, self.mode_btn,
            lambda: [(MODE_NAMES[n], n, n == app.n_evi) for n in (3, 2, 1, 0)],
            lambda n: app.click(("set_evidence_count", n)), self.f.norm)

        grid = self.grid = tk.Frame(self.body, bg=BG)
        grid.pack(fill="x", pady=(6, 4))
        self.ev_labels = {}
        hk = app.cfg["hotkeys"]["evidence"]
        for i, e in enumerate(EVIDENCE):
            key = hk[i].upper() if i < len(hk) else ""
            lbl = tk.Label(grid, text=f"{key}  {SHORT[e]}", bg=BG2, fg=FG, font=self.f.norm,
                           padx=6, pady=3, width=9, anchor="w")
            lbl.grid(row=i // 4, column=i % 4, padx=2, pady=2, sticky="we")
            self.clickable(lbl, ("evidence", e))
            self.ev_labels[e] = lbl

        # Comfort / Compact view switch and text size, next to the title (edit mode only).
        self.view_box = tk.Frame(self.bar, bg=BG)
        self.zoom_btns = []
        for sign, delta in (("−", -0.1), ("+", 0.1)):
            b = tk.Label(self.view_box, text=sign, bg=BG2, fg=FG, font=self.f.small_bold, padx=7, pady=0,
                         cursor="hand2")
            b.pack(side="left", padx=(0, 2), fill="y")
            self.clickable(b, ("ghost_text_size", delta))
            b.bind("<Enter>", lambda _e, b=b: b.config(fg=ACCENT), add="+")
            b.bind("<Leave>", lambda _e, b=b: b.config(fg=FG), add="+")
            self.zoom_btns.append(b)
        tk.Frame(self.view_box, bg=BG, width=8).pack(side="left")
        self.view_btns = {}
        for view, label in (("comfort", "COMFORT"), ("compact", "COMPACT")):
            b = tk.Label(self.view_box, text=label, bg=BG2, fg=FG, font=self.f.note, padx=7, pady=2,
                         cursor="hand2")
            b.pack(side="left", padx=(0, 2))
            self.clickable(b, ("set_ghost_view", view))
            self.view_btns[view] = b

        # Ghost cards in a 3-column grid.
        self.cols = 3
        self.col_px = self.f.small.measure("0") * int(app.cfg.get("ghost_card_chars", 30))
        self.list = tk.Frame(self.body, bg=BG)
        self.list.pack(fill="both", expand=True, pady=(4, 0))
        for c in range(self.cols):
            self.list.grid_columnconfigure(c, uniform="ghostcol", weight=1)
        self.empty = tk.Label(self.list, text="No ghost matches. Check your evidence.", bg=BG, fg=RED,
                              font=self.f.norm, anchor="w")
        self.more = tk.Label(self.list, text="", bg=BG2, fg=GOLD, font=self.f.small, padx=8)
        self.view = None
        self.cards = {}
        self._build_cards()

    def compact_cols(self):
        f, ghosts = self.f, self.app.ghosts
        gap = int(f.note.measure("0") * 1.3)
        name = max(f.small_bold.measure(g["name"]) for g in ghosts) + gap
        ev = max(f.note.measure(v) for v in SHORT.values()) + gap // 2
        speed = max(f.speed.measure(compact_texts(g)[0]) for g in ghosts) + gap
        los = max(f.note.measure(compact_texts(g)[1]) for g in ghosts)
        return [name, ev, ev, ev, speed, los]

    def _build_cards(self):
        view = "compact" if self.app.cfg.get("ghost_view") == "compact" else "comfort"
        if view == self.view:
            return
        for card in self.cards.values():
            card.frame.destroy()
        self.ccols = self.compact_cols()
        self._card_size = None
        self.compact_no_evidence = self.app.n_evi == 0
        cls = CompactRow if view == "compact" else GhostCard
        self.cards = {g["name"]: cls(self, self.list, g) for g in self.app.ghosts}
        self.view = view

    def on_resized(self, w, h):
        self.max_w, self.max_h = w, h
        self.render()

    def saved_size(self):
        return self.max_w, self.max_h

    def card_size(self):
        """Widest and tallest card in the current view and text size (all ghosts, uncrossed)."""
        if self._card_size is None:
            for c in self.cards.values():
                c.update(set(), set(), struck=False)
            self.win.update_idletasks()
            self._card_size = (max(c.frame.winfo_reqwidth() for c in self.cards.values()),
                               max(c.frame.winfo_reqheight() for c in self.cards.values()))
        return self._card_size

    def on_rescale(self):
        self._card_size = None
        self.col_px = self.f.small.measure("0") * int(self.app.cfg.get("ghost_card_chars", 30))
        self.ccols = self.compact_cols()
        for c in range(self.cols):
            self.list.grid_columnconfigure(c)
        for card in self.cards.values():
            card.set_wrap(self.col_px)

    def render(self):
        app = self.app
        cands = app.candidates()
        live = [g for g in cands if g["name"] not in app.excluded]
        mode = MODE_NAMES.get(app.n_evi, "")
        self.mode_btn.config(text=f"{mode}  ▾")
        self._build_cards()
        if self.view == "compact" and self.compact_no_evidence != (app.n_evi == 0):
            self.compact_no_evidence = app.n_evi == 0
            self._card_size = None
            for card in self.cards.values():
                card.set_wrap(None)
        for view, b in self.view_btns.items():
            on = view == self.view
            b.config(bg="#24435a" if on else BG2, fg=ACCENT if on else DIM)
        if app.edit_mode:
            self.subtitle.config(text=f"{len(live)} left")
            if not self.mode_btn.winfo_ismapped():
                self.mode_btn.pack(side="left", padx=(10, 0), before=self.subtitle)
                self.view_box.pack(side="right", padx=(10, 6))
        else:
            self.subtitle.config(text=f"{mode}  ·  {len(live)} left")
            self.mode_btn.pack_forget()
            self.view_box.pack_forget()
            self.mode_menu.close()

        # Apocalypse gives no evidence, so the evidence buttons go away.
        if app.n_evi == 0:
            self.grid.pack_forget()
        elif not self.grid.winfo_ismapped():
            self.grid.pack(fill="x", pady=(6, 4), before=self.list)

        hk = app.cfg["hotkeys"]
        for i, (e, lbl) in enumerate(self.ev_labels.items()):
            key = get_bind(hk, f"evidence:{i}").upper()
            lbl.config(text=f"{key}  {SHORT[e]}" if key else SHORT[e])
            s = app.evidence[e]
            disabled = app.n_evi == 0 and e != "Ghost Orbs"
            if s == FOUND:
                lbl.config(bg="#173b22", fg=GREEN, font=self.f.bold)
            elif s == RULED_OUT:
                lbl.config(bg="#3b1717", fg=RED, font=self.f.strike)
            else:
                lbl.config(bg=BG2, fg=DIM if disabled else FG, font=self.f.norm)

        found = {e for e, s in app.evidence.items() if s == FOUND}
        ruled = {e for e, s in app.evidence.items() if s == RULED_OUT}
        crossed = [g for g in cands if g["name"] in app.excluded]

        self._layout(live + crossed, found, ruled, bool(live))

    def _layout(self, ghosts, found, ruled, any_live):
        """Fill as many columns as fit the width, and as many rows as fit the maximum height."""
        app = self.app
        pad = 1 if self.view == "compact" else 2
        cw, ch = self.card_size()
        cw, ch = cw + 2 * pad, ch + 2 * pad
        fw = 2 * 12 + 2  # frame padding + border
        first = self.max_w is None or self.max_h is None
        if first and not self.win.winfo_ismapped():
            return  # sized once the window is on screen and can be measured
        if first:  # first run: 3 columns with every ghost showing
            self.max_w = 3 * cw + fw
        cols = max(1, (self.max_w - fw) // cw)
        if cols != self.cols:
            for c in range(max(cols, self.cols)):
                if c < cols:
                    self.list.grid_columnconfigure(c, uniform="ghostcol", weight=1, minsize=0)
                else:
                    self.list.grid_columnconfigure(c, uniform="", weight=0, minsize=0)
            self.cols = cols
        self.win.update_idletasks()
        top = self.list.winfo_y() + self.body.winfo_y() + self.frame.winfo_y()
        bottom = 8 + 1 + 4
        if first:
            self.max_h = 100000  # lay everything out, then keep the height it needed
        rows_fit = max(1, (self.max_h - top - bottom) // ch)
        cap = rows_fit * cols
        show = ghosts if len(ghosts) <= cap else ghosts[:cap - 1]
        hidden = len(ghosts) - len(show)

        shown = set()
        for idx, g in enumerate(show):
            card = self.cards[g["name"]]
            struck = g["name"] in app.excluded
            card.update(found, ruled, struck=struck)
            card.frame.grid(row=idx // cols, column=idx % cols, sticky="new" if struck else "nsew",
                            padx=pad, pady=pad)
            shown.add(g["name"])
        for name, card in self.cards.items():
            if name not in shown:
                card.frame.grid_forget()
        if hidden:
            idx = len(show)
            self.more.config(text=f"+{hidden} more · drag the corner to enlarge")
            self.more.grid(row=idx // cols, column=idx % cols, sticky="new", padx=pad, pady=pad)
        else:
            self.more.grid_forget()
        if not any_live:
            self.empty.grid(row=99, column=0, columnspan=cols, sticky="w", pady=4)
        else:
            self.empty.grid_forget()

        # Width is the user's; height shrinks to the rows in use (never past the maximum).
        rows_used = max(1, -(-(len(show) + (1 if hidden else 0)) // cols)) if show or hidden else 0
        need = top + rows_used * ch + bottom + (self.empty.winfo_reqheight() + 8 if not any_live else 0)
        if first:
            self.win.geometry(f"{self.max_w}x{self.win.winfo_reqheight()}")
            self.win.update_idletasks()
            top = self.list.winfo_y() + self.body.winfo_y() + self.frame.winfo_y()
            rows = -(-len(app.ghosts) // cols)
            self.max_h = max(self.win.winfo_reqheight(), top + rows * ch + bottom) + 2
            app.cfg["panels"][self.key].update(w=self.max_w, h=self.max_h)
            save_config(app.cfg)
        h = min(self.max_h, max(need, 90))
        w = min(self.max_w, cols * cw + fw)
        if self.win.winfo_width() != w or self.win.winfo_height() != h:
            self.win.geometry(f"{w}x{h}")


# --------------------------------------------------------------------------- #
# Footsteps window
# --------------------------------------------------------------------------- #
SPEED_STEPS = [50, 75, 100, 125, 150]  # ghost speed % options from the custom difficulty


class FootstepPanel(Panel):
    anchor_right = True

    def on_rescale(self):
        self.slider.config(height=self._slider_h())

    def build(self):
        app = self.app
        row = tk.Frame(self.body, bg=BG)
        row.pack(fill="x", pady=(4, 0))
        self.bpm = tk.Label(row, text="–.––", bg=BG, fg=ACCENT, font=self.f.huge, width=4, anchor="w")  # big m/s
        self.bpm.pack(side="left")
        side = tk.Frame(row, bg=BG)
        side.pack(side="left", fill="x", padx=(6, 0))
        tk.Label(side, text="m/s", bg=BG, fg=DIM, font=self.f.norm, anchor="w").pack(fill="x")
        self.speed = tk.Label(side, text="", bg=BG, fg=FG, font=self.f.norm, anchor="w")
        self.speed.pack(fill="x")
        self.dots = tk.Label(self.body, text="", bg=BG, fg=ACCENT, font=self.f.bold, anchor="w")
        self.dots.pack(fill="x")
        self.hint = tk.Label(self.body, text="", bg=BG, fg=DIM, font=self.f.small, anchor="w", justify="left")
        self.hint.pack(fill="x")

        # Ghost speed slider (edit mode only, in place of the dots and hint lines): a drawn
        # track that snaps to the five custom-difficulty values.
        self.slider_box = tk.Frame(self.body, bg=BG)
        tk.Label(self.slider_box, text="Ghost speed", bg=BG, fg=FG, font=self.f.small,
                 anchor="w").pack(fill="x")
        self.slider = tk.Canvas(self.slider_box, bg=BG, highlightthickness=0, bd=0, cursor="hand2",
                                height=self._slider_h())
        self.slider.pack(fill="x", pady=(2, 0))
        self.slider.bind("<Configure>", lambda _e: self._draw_slider())
        self.slider.bind("<Button-1>", self._slider_pick)
        self.slider.bind("<B1-Motion>", self._slider_pick)

        self.speed_f = tk.Label(self.body, text="", bg=BG2, fg=FG, font=self.f.norm, anchor="w", padx=6, pady=2)
        self.speed_f.pack(fill="x", pady=(6, 2))
        self.los_f = tk.Label(self.body, text="", bg=BG2, fg=FG, font=self.f.norm, anchor="w", padx=6, pady=2)
        self.los_f.pack(fill="x", pady=2)
        self.clickable(self.speed_f, ("speed_filter",))
        self.clickable(self.los_f, ("los_filter",))

    def _slider_h(self):
        return self.f.note.metrics("linespace") + 22

    def _slider_x(self, i, w):
        pad = 16
        return pad + i * (w - 2 * pad) / (len(SPEED_STEPS) - 1)

    def _slider_index(self):
        pct = float(self.app.cfg["ghost_speed_percent"])
        return min(range(len(SPEED_STEPS)), key=lambda i: abs(SPEED_STEPS[i] - pct))

    def _slider_pick(self, e):
        w = max(self.slider.winfo_width(), 1)
        i = min(range(len(SPEED_STEPS)), key=lambda k: abs(self._slider_x(k, w) - e.x))
        if SPEED_STEPS[i] != int(self.app.cfg["ghost_speed_percent"]):
            self.app.click(("set_speed_percent", SPEED_STEPS[i]))

    def _draw_slider(self):
        c = self.slider
        c.delete("all")
        w = c.winfo_width()
        if w < 40:
            return
        cur = self._slider_index()
        y = 9
        x0, x1 = self._slider_x(0, w), self._slider_x(len(SPEED_STEPS) - 1, w)
        c.create_line(x0, y, x1, y, fill="#2f3742", width=4, capstyle="round")
        c.create_line(x0, y, self._slider_x(cur, w), y, fill=ACCENT, width=4, capstyle="round")
        for i, pct in enumerate(SPEED_STEPS):
            x = self._slider_x(i, w)
            on = i == cur
            if on:
                c.create_oval(x - 8, y - 8, x + 8, y + 8, fill=GOLD, outline=BG, width=2)
            else:
                c.create_oval(x - 4, y - 4, x + 4, y + 4, fill=ACCENT if i < cur else "#3a434f", width=0)
            c.create_text(x, y + 14, text=f"{pct}%", anchor="n", font=self.f.note,
                          fill=GOLD if on else DIM)

    def render(self):
        app = self.app
        hk = app.cfg["hotkeys"]
        pct = float(app.cfg["ghost_speed_percent"])
        self.subtitle.config(text=f"ghost speed {pct:.0f}%")
        if app.tap_bpm is not None:
            self.bpm.config(text=f"{shown(app.tap_speed):.2f}", fg=ACCENT)
            self.speed.config(text=f"{app.tap_bpm:.0f} bpm · {len(app.taps)} taps")
            n = sum(1 for g in app.candidates() if app.speed_match(g))
            self.hint.config(text=f"{n} candidate ghost{'s' if n != 1 else ''} can move at this speed")
        else:
            self.bpm.config(text="–.––", fg=DIM)
            self.speed.config(text="keep tapping…" if app.taps else "")
            tap = hk.get("tap") or "your tap key"
            self.hint.config(text=f"Tap {tap.upper()} on every footstep (resets after 5s)")
        self.dots.config(text="● " * min(len(app.taps), 16))

        # In edit mode the slider takes the place of the dots and hint lines.
        if app.edit_mode:
            if not self.slider_box.winfo_ismapped():
                self.dots.pack_forget()
                self.hint.pack_forget()
                self.slider_box.pack(fill="x", pady=(4, 0), before=self.speed_f)
            self._draw_slider()
        elif self.slider_box.winfo_ismapped() or not self.dots.winfo_ismapped():
            self.slider_box.pack_forget()
            self.dots.pack(fill="x", before=self.speed_f)
            self.hint.pack(fill="x", before=self.speed_f)

        sf = app.speed_filter or "any"
        def tag(k):
            return f"[{hk[k].upper()}] " if hk.get(k) else ""
        self.speed_f.config(text=f"{tag('speed_filter')}Speed filter: {sf}",
                            fg=GOLD if app.speed_filter else FG)
        lf = {None: "any", True: "speeds up in LOS", False: "no LOS speed-up"}[app.los_filter]
        self.los_f.config(text=f"{tag('los_filter')}LOS: {lf}",
                          fg=GOLD if app.los_filter is not None else FG)


# --------------------------------------------------------------------------- #
# Timers window
# --------------------------------------------------------------------------- #
TIMERS = [("smudge", "Smudge"), ("cooldown", "Hunt cooldown"), ("hunt", "Hunt"),
          ("sound", "Paranormal sound")]


class TimerPanel(Panel):
    anchor_right = True

    BAR_W = 340

    def build(self):
        app = self.app
        hk = app.cfg["hotkeys"]
        self.rows = {}
        self.boxes = {}
        # Checkboxes next to the title (edit mode): which timers the window shows.
        self.checks = tk.Frame(self.bar, bg=BG)
        self.show_btns = {}
        for key, label in TIMERS:
            cb = tk.Label(self.checks, text="", bg=BG, font=self.f.small, padx=3, cursor="hand2")
            cb.pack(side="left", padx=(0, 4))
            self.clickable(cb, ("toggle_timer_shown", key))
            self.show_btns[key] = (cb, label)
        for key, label in TIMERS:
            hot = hk.get(f"{key}_timer", "")
            box = tk.Frame(self.body, bg=BG)
            box.pack(fill="x", pady=(6, 2))
            self.boxes[key] = box
            top = tk.Frame(box, bg=BG)
            top.pack(fill="x")
            name = tk.Label(top, text=f"[{hot.upper()}] {label}", bg=BG, fg=FG, font=self.f.bold, anchor="w")
            name.pack(side="left")
            val = tk.Label(top, text="idle", bg=BG, fg=DIM, font=self.f.big, anchor="e")
            val.pack(side="right")
            bar = tk.Canvas(box, width=int(self.BAR_W * self.scale), height=14, bg=BG2, highlightthickness=0)
            bar.pack(fill="x", pady=(2, 0))
            note = tk.Label(box, text="", bg=BG, fg=DIM, font=self.f.small, anchor="w")
            note.pack(fill="x")
            action = (f"{key}_timer",)
            for wdg in (name, val, bar):
                self.clickable(wdg, action)
            self.rows[key] = (val, bar, note)
            self.names = getattr(self, "names", {})
            self.names[key] = (name, label, action[0])

    def on_rescale(self):
        for _val, bar, _note in self.rows.values():
            bar.config(width=int(self.BAR_W * self.scale))

    def _bar(self, canvas, frac, marks, color):
        canvas.delete("all")
        w = max(canvas.winfo_width(), int(self.BAR_W * self.scale))
        canvas.create_rectangle(0, 0, w * max(0.0, min(frac, 1.0)), 14, fill=color, width=0)
        for m in marks:
            canvas.create_line(w * m, 0, w * m, 14, fill="#000000", width=2)

    def _sync_rows(self):
        """Only ticked timers show, in edit mode and in game."""
        app = self.app
        shown = app.cfg.get("timers_shown", {})
        if app.edit_mode and not self.checks.winfo_manager():
            self.checks.pack(side="left", padx=(12, 0))
        elif not app.edit_mode:
            self.checks.pack_forget()
        for key, box in self.boxes.items():
            on = shown.get(key, True)
            cb, label = self.show_btns[key]
            cb.config(text=f"{'☑' if on else '☐'} {label}", fg=GREEN if on else DIM)
            want = on
            if want and not box.winfo_manager():
                after = [k for k, _ in TIMERS[TIMERS.index((key, dict(TIMERS)[key])) + 1:]
                         if self.boxes[k].winfo_manager()]
                opts = {"before": self.boxes[after[0]]} if after else {}
                box.pack(fill="x", pady=(6, 2), **opts)
            elif not want and box.winfo_manager():
                box.pack_forget()

    def render(self):
        app = self.app
        now = time.perf_counter()
        self._sync_rows()
        for name, label, bid in self.names.values():
            key = app.cfg["hotkeys"].get(bid, "")
            name.config(text=f"[{key.upper()}] {label}" if key else label)

        val, bar, note = self.rows["smudge"]
        if app.smudge_start:
            el = now - app.smudge_start
            val.config(text=f"{el:.0f}s", fg=FG)
            passed = [n for n, s in (("Demon", 60), ("Standard", 90), ("Spirit", 180)) if el >= s]
            if el < 60:
                note.config(text=f"No hunts yet · Demon can hunt in {60 - el:.0f}s", fg=DIM)
            elif el < 90:
                note.config(text=f"Hunt now = Demon · others in {90 - el:.0f}s", fg=GOLD)
            elif el < 180:
                note.config(text=f"Hunt now = not a Spirit · Spirit in {180 - el:.0f}s", fg=GOLD)
            else:
                note.config(text="Any ghost can hunt again", fg=GREEN)
            self._bar(bar, el / 180, (60 / 180, 90 / 180), GOLD if passed else ACCENT)
            if el > 240:
                app.smudge_start = None
        else:
            val.config(text="idle", fg=DIM)
            note.config(text="Start when you smudge the ghost (marks: Demon 60s · 90s · Spirit 180s)", fg=DIM)
            self._bar(bar, 0, (60 / 180, 90 / 180), ACCENT)

        val, bar, note = self.rows["cooldown"]
        if app.cooldown_start:
            el = now - app.cooldown_start
            left = max(0.0, 25 - el)
            val.config(text=f"{left:.1f}s" if left else "ready", fg=GREEN if not left else FG)
            note.config(text=f"Demon can hunt in {max(0.0, 20 - el):.1f}s" if el < 20 else
                        ("Demon can hunt now" if left else "Any ghost can hunt again"),
                        fg=GOLD if 20 <= el < 25 else DIM)
            self._bar(bar, el / 25, (20 / 25,), GREEN if not left else RED)
            if el > 35:
                app.cooldown_start = None
        else:
            val.config(text="idle", fg=DIM)
            note.config(text="Start when a hunt ends (25s, Demon 20s)", fg=DIM)
            self._bar(bar, 0, (20 / 25,), RED)

        val, bar, note = self.rows["hunt"]
        if app.hunt_start:
            el = now - app.hunt_start
            val.config(text=f"{el:.1f}s", fg=RED)
            note.config(text="Hunting · press again when it ends (starts the cooldown)", fg=RED)
            self._bar(bar, el / 60, (), RED)
        else:
            val.config(text="idle", fg=DIM)
            note.config(text="Start when a hunt begins; press again when it ends", fg=DIM)
            self._bar(bar, 0, (), RED)

        val, bar, note = self.rows["sound"]
        if app.sound_start:
            el = now - app.sound_start
            val.config(text=f"{el:.0f}s", fg=FG)
            note.config(text="Since the last paranormal sound · press again on the next one", fg=DIM)
            self._bar(bar, el / 120, (), ACCENT)
            if el > 600:
                app.sound_start = None
        else:
            val.config(text="idle", fg=DIM)
            note.config(text="Press when you hear a paranormal sound; it counts up from there", fg=DIM)
            self._bar(bar, 0, (), ACCENT)


# --------------------------------------------------------------------------- #
# Map window
# --------------------------------------------------------------------------- #
class MapPanel(Panel):
    resizable = True

    def build(self):
        app = self.app
        self.maps = app.maps
        self._cache = {}
        self._photo = None
        self._after = None
        self._last_size = None

        self.listbox = tk.Listbox(self.body, bg=BG2, fg=FG, font=self.f.small, bd=0, highlightthickness=0,
                                  selectbackground="#2c4a5a", selectforeground=ACCENT, activestyle="none",
                                  width=26, exportselection=False)
        for m in self.maps:
            self.listbox.insert("end", f"{m['size']}  {m['name']}")
        self.listbox.bind("<<ListboxSelect>>", self._on_select)
        self.image = tk.Label(self.body, bg=BG, fg=DIM, font=self.f.norm)
        self.image.pack(side="left", fill="both", expand=True)
        self.image.bind("<Configure>", lambda _e: self._schedule())
        self.credit = tk.Label(self.frame, text="map art: Fantismal / Zero-Network", bg=BG, fg=DIM,
                               font=self.f.tiny, anchor="e")
        self.credit.pack(fill="x", side="bottom")
        self._select_current()

    def _select_current(self):
        ids = [m["id"] for m in self.maps]
        sel = self.app.cfg.get("selected_map")
        idx = ids.index(sel) if sel in ids else 0
        if self.maps:
            self.listbox.selection_clear(0, "end")
            self.listbox.selection_set(idx)
            self.listbox.see(idx)

    def current(self):
        ids = [m["id"] for m in self.maps]
        sel = self.app.cfg.get("selected_map")
        return self.maps[ids.index(sel)] if sel in ids else (self.maps[0] if self.maps else None)

    def _on_select(self, _e):
        sel = self.listbox.curselection()
        if sel:
            self.app.set_map(self.maps[sel[0]]["id"])

    def step(self, delta):
        if not self.maps:
            return
        ids = [m["id"] for m in self.maps]
        cur = self.current()["id"]
        self.app.set_map(ids[(ids.index(cur) + delta) % len(ids)])

    def apply_style(self):
        super().apply_style()
        if self.app.edit_mode:
            self.listbox.pack(side="left", fill="y", padx=(0, 8), before=self.image)
        else:
            self.listbox.pack_forget()
        self._schedule()

    def _schedule(self):
        if self._after:
            self.win.after_cancel(self._after)
        self._after = self.win.after(120, self._draw)

    def _draw(self):
        self._after = None
        m = self.current()
        if not m:
            self.image.config(text="No maps found. Run download_maps.py", image="")
            return
        if Image is None:
            self.image.config(text="Install Pillow to show maps:  python -m pip install pillow", image="")
            return
        w, h = self.image.winfo_width(), self.image.winfo_height()
        if w < 20 or h < 20:
            return
        key = (m["id"], w, h)
        if key == self._last_size:
            return
        if m["id"] not in self._cache:
            self._cache = {m["id"]: Image.open(os.path.join(MAPS_DIR, m["id"] + ".png")).convert("RGB")}
        src = self._cache[m["id"]]
        scale = min(w / src.width, h / src.height)
        size = (max(1, int(src.width * scale)), max(1, int(src.height * scale)))
        self._photo = ImageTk.PhotoImage(src.resize(size, Image.LANCZOS))
        self.image.config(image=self._photo, text="")
        self._last_size = key

    def render(self):
        m = self.current()
        self.subtitle.config(text=f"{m['name']}  ({m['size']})" if m else "")
        self._select_current()
        self._schedule()


# --------------------------------------------------------------------------- #
# Toolbar (edit mode only)
# --------------------------------------------------------------------------- #
class ToolbarPanel(Panel):
    def _build_credits(self):
        """A box attached to the toolbar's right edge: who made the overlay and what it's built on."""
        cw = self.credits = tk.Toplevel(self.app.root)
        cw.withdraw()
        cw.overrideredirect(True)
        cw.attributes("-topmost", True)
        cw.configure(bg=GOLD)
        inner = tk.Frame(cw, bg=BG, padx=12, pady=4)
        inner.pack(fill="both", expand=True, padx=1, pady=1)
        def link(text, url, pady=(0, 0)):
            lbl = tk.Label(inner, text=text, bg=BG, fg=ACCENT, font=self.f.small, anchor="w", cursor="hand2")
            lbl.pack(fill="x", pady=pady)
            lbl.bind("<Button-1>", lambda _e: webbrowser.open(url))

        tk.Label(inner, text="Overlay by w1ndsurf", bg=BG, fg=GOLD, font=self.f.title, anchor="w").pack(fill="x")
        link("windsurf-dev on GitHub ↗", OVERLAY_REPO)
        tk.Label(inner, text="Original cheat sheet by Ty Bayn & contributors", bg=BG, fg=FG, font=self.f.small,
                 anchor="w").pack(fill="x", pady=(3, 0))
        link("tybayn on GitHub ↗", CHEAT_SHEET_REPO)
        self.win.bind("<Configure>", lambda e: self._place_credits() if e.widget is self.win else None, add="+")

    def _place_credits(self):
        w = self.win
        if not self.shown or not w.winfo_ismapped():
            return
        self.credits.update_idletasks()
        h = max(w.winfo_height(), self.credits.winfo_reqheight())
        self.credits.geometry(f"{self.credits.winfo_reqwidth()}x{h}+{w.winfo_x() + w.winfo_width() - 1}+{w.winfo_y()}")

    def show(self):
        super().show()
        self.credits.deiconify()
        self._place_credits()
        user32.SetWindowPos(int(self.credits.wm_frame(), 16), HWND_TOPMOST, 0, 0, 0, 0, SWP_FLAGS)

    def hide(self):
        super().hide()
        self.credits.withdraw()

    def keep_on_top(self):
        super().keep_on_top()
        if self.shown:
            user32.SetWindowPos(int(self.credits.wm_frame(), 16), HWND_TOPMOST, 0, 0, 0, 0, SWP_FLAGS)

    def build(self):
        app = self.app
        self.title.config(fg=GOLD)
        hk = app.cfg["hotkeys"]
        self.subtitle.config(text=f"mouse unlocked · {hk['edit_mode'].upper()} to return to the game")
        row = tk.Frame(self.body, bg=BG)
        row.pack(fill="x", pady=(6, 0))
        self.toggles = {}
        for key, title in PANEL_TITLES.items():
            b = tk.Label(row, text=title, bg=BG2, fg=FG, font=self.f.bold, padx=10, pady=4, cursor="hand2")
            b.pack(side="left", padx=(0, 4))
            b.bind("<Button-1>", lambda _e, k=key: app.set_panel_visible(k, not app.cfg["panels"][k]["visible"]))
            self.toggles[key] = b
        b = tk.Label(row, text="CONTROLS", bg=BG2, fg=DIM, font=self.f.bold, padx=10, pady=4, cursor="hand2")
        b.pack(side="left", padx=(0, 4))
        self.clickable(b, ("toggle_controls",))
        self.controls_btn = b
        b = tk.Label(row, text="TELLS", bg=BG2, fg=FG, font=self.f.bold, padx=10, pady=4, cursor="hand2")
        b.pack(side="left", padx=(0, 4))
        self.clickable(b, ("toggle_tells",))
        self.tells_btn = b
        tk.Frame(row, bg=BG, width=14).pack(side="left")
        for text, action, color in (("Reset round", ("reset",), FG), ("Quit", ("quit",), RED)):
            b = tk.Label(row, text=text, bg=BG2, fg=color, font=self.f.norm, padx=8, pady=4, cursor="hand2")
            b.pack(side="left", padx=(0, 4))
            self.clickable(b, action)
        tk.Label(self.body, text="Drag a window by its title · — hides it · drag the white corner to resize · "
                                 "click evidence, ghosts, filters or timers to change them",
                 bg=BG, fg=DIM, font=self.f.small, anchor="w").pack(fill="x", pady=(6, 0))
        self._build_credits()

    def render(self):
        app = self.app
        for key, b in self.toggles.items():
            on = app.cfg["panels"][key]["visible"]
            b.config(bg="#173b22" if on else BG2, fg=GREEN if on else DIM)
        on = app.controls_open
        self.controls_btn.config(bg="#173b22" if on else BG2, fg=GREEN if on else DIM)
        on = app.cfg["panels"]["tells"]["visible"]
        self.tells_btn.config(bg="#173b22" if on else BG2, fg=GREEN if on else DIM)
        key = app.cfg["hotkeys"].get("edit_mode") or "(unbound)"
        self.subtitle.config(text=f"mouse unlocked · {key.upper()} to return to the game")


# --------------------------------------------------------------------------- #
# Tells window - edit mode only: search, ghost list, tells and footstep playback
# --------------------------------------------------------------------------- #
class TellsPanel(Panel):
    def _list_rows(self):
        line = self.f.norm.metrics("linespace") + 1
        fit = (self.win.winfo_screenheight() - 220 - 3 * line) // line
        return max(10, min(len(self.app.ghosts), fit))

    def on_rescale(self):
        self.list.config(height=self._list_rows())

    def build(self):
        app = self.app
        self.hide_btn.bind("<Button-1>", lambda _e: app.click(("toggle_tells",)))
        self.subtitle.config(text="search a ghost · click it for tells and footsteps")
        self.selected = None
        self.material = app.cfg.get("footstep_material", "Default")
        if self.material not in steps.MATERIALS:
            self.material = steps.MATERIALS[0] if steps.MATERIALS else "Default"
        self.playing = None

        cols = tk.Frame(self.body, bg=BG)
        cols.pack(fill="both", expand=True, pady=(6, 0))

        left = tk.Frame(cols, bg=BG)
        left.pack(side="left", fill="y")
        self.query = tk.StringVar()
        self.search = tk.Entry(left, textvariable=self.query, bg=BG2, fg=FG, insertbackground=FG,
                               font=self.f.norm, relief="flat", width=16, highlightthickness=1,
                               highlightbackground=BORDER, highlightcolor=ACCENT)
        self.search.pack(fill="x", ipady=3)
        self.search.bind("<FocusIn>", lambda _e: setattr(app, "typing", True))
        self.search.bind("<FocusOut>", lambda _e: setattr(app, "typing", False))
        self.search.bind("<Button-1>", lambda _e: self.search.focus_set())
        self.search.bind("<Return>", lambda _e: self._pick_first())
        self.search.bind("<Down>", lambda _e: (self.list.focus_set(), self.list.selection_set(0)))
        self.query.trace_add("write", lambda *_: self._refill())
        self.list = tk.Listbox(left, bg=BG2, fg=FG, font=self.f.norm, height=self._list_rows(), width=16,
                               relief="flat", bd=0, highlightthickness=0, activestyle="none",
                               selectbackground="#24435a", selectforeground=ACCENT, exportselection=False)
        self.list.pack(fill="y", expand=True, pady=(6, 0))
        self.list.bind("<<ListboxSelect>>", self._on_select)

        right = self.right = tk.Frame(cols, bg=BG, padx=14)
        right.pack(side="left", fill="both", expand=True)
        self.name = tk.Label(right, text="", bg=BG, fg=FG, font=self.f.big, anchor="w")
        self.name.pack(fill="x")
        self.facts = tk.Label(right, text="", bg=BG, fg=DIM, font=self.f.small, anchor="w", justify="left")
        self.facts.pack(fill="x")
        tk.Label(right, text="TELLS", bg=BG, fg=ACCENT, font=self.f.bold, anchor="w").pack(fill="x", pady=(8, 2))
        self.tells = tk.Text(right, bg=BG2, fg=FG, font=self.f.small, wrap="word", width=54, height=13,
                             relief="flat", bd=0, padx=8, pady=6, highlightthickness=0, cursor="arrow",
                             spacing1=2, spacing3=4)
        self.tells.tag_configure("bullet", foreground=ACCENT)
        self.tells.pack(fill="both", expand=True)
        self.tells.config(state="disabled")

        head = tk.Frame(right, bg=BG)
        head.pack(fill="x", pady=(10, 4))
        tk.Label(head, text="FOOTSTEPS", bg=BG, fg=ACCENT, font=self.f.bold).pack(side="left")
        tk.Label(head, text="floor", bg=BG, fg=DIM, font=self.f.small).pack(side="left", padx=(14, 4))
        self.mat_btn = tk.Label(head, text="", bg=BG2, fg=FG, font=self.f.norm, padx=8, pady=2, cursor="hand2")
        self.mat_btn.pack(side="left")
        self.mat_menu = Dropdown(
            self, self.mat_btn,
            lambda: [(m, m, m == self.material) for m in steps.MATERIALS],
            lambda m: app.click(("footstep_material", m)), self.f.norm)
        self.btn_row = tk.Frame(right, bg=BG)
        self.btn_row.pack(fill="x")
        self.note = tk.Label(right, text="", bg=BG, fg=DIM, font=self.f.note, anchor="w", justify="left")
        self.note.pack(fill="x", pady=(4, 0))
        self._refill()
        self._pick(app.ghosts[0]["name"])

    def _matches(self):
        """Names starting with the search first, then names containing it, then tells matches."""
        q = self.query.get().strip().lower()
        if not q:
            return list(self.app.ghosts)
        def rank(g):
            n = g["name"].lower()
            words = n.replace("the ", "").split()
            if n.startswith(q) or any(w.startswith(q) for w in words):
                return 0
            if q in n:
                return 1
            if len(q) > 2 and any(q in t.lower() for t in g["tells"]):
                return 2
            return None
        ranked = [(rank(g), i, g) for i, g in enumerate(self.app.ghosts)]
        return [g for r, _i, g in sorted(x for x in ranked if x[0] is not None)]

    def _refill(self):
        self.shown_names = [g["name"] for g in self._matches()]
        self.list.delete(0, "end")
        for n in self.shown_names:
            self.list.insert("end", n)
        if self.selected in self.shown_names:
            i = self.shown_names.index(self.selected)
            self.list.selection_set(i)
            self.list.see(i)

    def _pick_first(self):
        if self.shown_names:
            self._pick(self.shown_names[0])

    def _on_select(self, _e):
        sel = self.list.curselection()
        if sel:
            self._pick(self.shown_names[sel[0]])

    def _pick(self, name):
        if name == self.selected:
            return
        self.selected = name
        self.stop()
        g = next(x for x in self.app.ghosts if x["name"] == name)
        self.name.config(text=name)
        base, _los, classes, _t = speed_details(g)
        ev = " · ".join(g["evidence"])
        self.facts.config(text=f"{ev}    hunt {'/'.join(g['hunt_sanity'])}\n{base}  ({classes})")
        t = self.tells
        t.config(state="normal")
        t.delete("1.0", "end")
        for line in g["tells"]:
            t.insert("end", "•  ", "bullet")
            t.insert("end", line + "\n")
        t.config(state="disabled")
        self.list.selection_clear(0, "end")
        if name in self.shown_names:
            self.list.selection_set(self.shown_names.index(name))
        self._build_buttons(g)
        self.render()

    def _speed_options(self, g):
        """(label, base m/s, LOS top m/s or None) for each footstep clip worth hearing."""
        sp = g["speeds"]
        opts = []
        if g["speed_kind"] == "range" and len(sp) >= 2:
            lo, hi = sp[0], sp[1]
            vals = [lo, round((lo + hi) / 2, 2), hi]
        else:
            vals = sorted(set(sp))
        for v in vals:
            opts.append((f"{shown(v):g} m/s", v, None))
        if g["has_los"] and g["name"] != "The Mimic":
            capped = any(LOS_CAPPED.search(x) for x in g["tells"]) and BASE_SPEED in sp
            base = BASE_SPEED if capped else max(sp)
            top = round(base * LOS_MULT + 1e-9, 2)
            opts.append((f"LOS {shown(base):g} → {shown(top):g}", base, top))
        return opts

    def _build_buttons(self, g):
        for w in self.btn_row.winfo_children():
            w.destroy()
        self.options = self._speed_options(g)
        self.play_btns = []
        for i, (label, _b, _t) in enumerate(self.options):
            b = tk.Label(self.btn_row, text=f"▶ {label}", bg=BG2, fg=FG, font=self.f.norm,
                         padx=8, pady=3, cursor="hand2")
            b.pack(side="left", padx=(0, 4))
            self.clickable(b, ("play_steps", i))
            self.play_btns.append(b)
        b = tk.Label(self.btn_row, text="■ Stop", bg=BG2, fg=RED, font=self.f.norm, padx=8, pady=3,
                     cursor="hand2")
        b.pack(side="left", padx=(8, 0))
        self.clickable(b, ("stop_steps",))

    def play(self, idx):
        if not steps.available() or idx >= len(self.options):
            return
        pct = float(self.app.cfg["ghost_speed_percent"])
        _label, base, top = self.options[idx]
        if top is None:
            times = steps.steady_times(steps.speed_to_bpm(base, pct))
        else:
            times = steps.los_times(steps.speed_to_bpm(base, pct), steps.speed_to_bpm(top, pct),
                                    aswang=self.selected == "Aswang")
        secs = steps.play_times(times, self.material)
        self.playing = idx
        if getattr(self, "_done_job", None):
            self.win.after_cancel(self._done_job)
        self._done_job = self.win.after(int(secs * 1000) + 100, self._finished)
        self.render()

    def _finished(self):
        self._done_job = None
        self.playing = None
        self.render()

    def stop(self):
        steps.stop()
        if getattr(self, "_done_job", None):
            self.win.after_cancel(self._done_job)
            self._done_job = None
        self.playing = None
        self.render()

    def render(self):
        self.mat_btn.config(text=f"{self.material} ▾")
        for i, b in enumerate(getattr(self, "play_btns", [])):
            on = i == self.playing
            b.config(bg="#24435a" if on else BG2, fg=ACCENT if on else FG)
        pct = float(self.app.cfg["ghost_speed_percent"])
        if not steps.available():
            self.note.config(text="No footstep sounds found: run  python download_footsteps.py", fg=GOLD)
        elif self.playing is not None:
            _l, base, top = self.options[self.playing]
            bpm = steps.speed_to_bpm(base, pct)
            if top is None:
                what = f"{bpm:.0f} bpm for 5s"
            else:
                what = f"LOS ramp {bpm:.0f} → {steps.speed_to_bpm(top, pct):.0f} bpm"
            self.note.config(text=f"Playing {what} · {self.material}", fg=DIM)
        else:
            self.note.config(text="", fg=DIM)


# --------------------------------------------------------------------------- #
# Controls (key rebinding) window - edit mode only
# --------------------------------------------------------------------------- #
BINDABLE = (
    [(f"evidence:{i}", f"Evidence: {e}") for i, e in enumerate(EVIDENCE)] + [
        ("tap", "Footstep tap"),
        ("speed_filter", "Cycle speed filter"),
        ("los_filter", "Cycle LOS filter"),
        ("smudge_timer", "Smudge timer"),
        ("cooldown_timer", "Hunt cooldown timer"),
        ("hunt_timer", "Hunt timer"),
        ("sound_timer", "Paranormal sound timer"),
        ("evidence_count", "Cycle evidence count"),
        ("reset", "Reset round"),
        ("toggle_visible", "Hide / show all windows"),
        ("edit_mode", "Edit mode (unlock mouse)"),
        ("map_next", "Next map"),
        ("map_prev", "Previous map"),
        ("ghost_view", "Ghosts: comfort / compact"),
        ("ghost_smaller", "Ghosts: smaller"),
        ("ghost_bigger", "Ghosts: bigger"),
    ])


def get_bind(hotkeys, bind_id):
    if bind_id.startswith("evidence:"):
        lst = hotkeys["evidence"]
        i = int(bind_id.split(":")[1])
        return lst[i] if i < len(lst) else ""
    return hotkeys.get(bind_id, "")


def set_bind(hotkeys, bind_id, key):
    if bind_id.startswith("evidence:"):
        lst = hotkeys["evidence"]
        i = int(bind_id.split(":")[1])
        while len(lst) <= i:
            lst.append("")
        lst[i] = key
    else:
        hotkeys[bind_id] = key


class ControlsPanel(Panel):
    def build(self):
        app = self.app
        self.subtitle.config(text="click a key, then press the new one · Esc cancels")
        grid = tk.Frame(self.body, bg=BG)
        grid.pack(fill="x", pady=(6, 0))
        self.key_btns = {}
        for r, (bid, label) in enumerate(BINDABLE):
            tk.Label(grid, text=label, bg=BG, fg=FG, font=self.f.norm, anchor="w").grid(
                row=r, column=0, sticky="w", padx=(0, 12), pady=1)
            kb = tk.Label(grid, text="", bg=BG2, fg=ACCENT, font=self.f.bold, width=14, pady=2, cursor="hand2")
            kb.grid(row=r, column=1, sticky="we", pady=1)
            self.clickable(kb, ("start_capture", bid))
            clr = tk.Label(grid, text=" ✕ ", bg=BG2, fg=DIM, font=self.f.norm, cursor="hand2")
            clr.grid(row=r, column=2, padx=(4, 0), pady=1)
            self.clickable(clr, ("clear_bind", bid))
            self.key_btns[bid] = kb
        self.status = tk.Label(self.body, text="", bg=BG, fg=DIM, font=self.f.small, anchor="w",
                               justify="left", wraplength=420)
        self.status.pack(fill="x", pady=(8, 2))
        row = tk.Frame(self.body, bg=BG)
        row.pack(fill="x", pady=(2, 0))
        b = tk.Label(row, text="Reset all to defaults", bg=BG2, fg=FG, font=self.f.norm, padx=8, pady=3,
                     cursor="hand2")
        b.pack(side="left")
        self.clickable(b, ("reset_binds",))
        b = tk.Label(row, text="Close", bg=BG2, fg=FG, font=self.f.norm, padx=8, pady=3, cursor="hand2")
        b.pack(side="right")
        self.clickable(b, ("toggle_controls",))

    def render(self):
        app = self.app
        hk = app.cfg["hotkeys"]
        for bid, kb in self.key_btns.items():
            if app.capturing == bid:
                kb.config(text="press a key / button…", fg=GOLD, bg="#3a3210")
            else:
                key = get_bind(hk, bid)
                kb.config(text=key.upper() if key else "—", fg=ACCENT if key else DIM, bg=BG2)
        hint = ("Any keyboard key, or mouse buttons 3-5 (middle and the two side buttons). "
                "They fire even while you hold movement keys.")
        if mouse is None:
            hint = "Keyboard keys only (install the 'mouse' package for side buttons)."
        self.status.config(text=app.bind_status or hint,
                           fg=GOLD if app.bind_status else DIM)


# --------------------------------------------------------------------------- #
# App
# --------------------------------------------------------------------------- #
class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.cfg = load_config(sw, sh)
        SPEED_SHOWN[0] = float(self.cfg["ghost_speed_percent"]) / 100
        self.ghosts = load_ghosts()
        self.maps = load_maps()
        self.events = queue.Queue()

        self.evidence = {e: UNKNOWN for e in EVIDENCE}
        self.n_evi = int(self.cfg["evidence_count"])
        self.speed_filter = None
        self.los_filter = None
        self.excluded = set()
        self.taps = []
        self.tap_bpm = None
        self.tap_speed = None
        self.smudge_start = None
        self.cooldown_start = None
        self.hunt_start = None
        self.sound_start = None
        self.edit_mode = False
        self.all_visible = True
        self.game_hwnd = None
        self.controls_open = False
        self.capturing = None   # bind id waiting for a key press in the Controls window
        self.bind_status = ""
        self.typing = False     # search box has focus: don't treat keys as hotkeys

        fs = int(self.cfg["font_size"])
        self.base_font = fs

        self.panels = {
            "ghosts": GhostPanel(self, "ghosts", "GHOSTS"),
            "footsteps": FootstepPanel(self, "footsteps", "FOOTSTEPS"),
            "timers": TimerPanel(self, "timers", "TIMERS"),
            "map": MapPanel(self, "map", "MAP"),
        }
        self.toolbar = ToolbarPanel(self, "toolbar", "PHASMO OVERLAY · EDIT MODE")
        self.controls = ControlsPanel(self, "controls", "CONTROLS")
        self.tells = TellsPanel(self, "tells", "TELLS")
        self.render()
        self._auto_layout(sw)
        self._sync_visibility()

        self._bind_keys()
        self.render()
        self.root.after(150, self.render)
        self.root.after(30, self._poll_events)
        self.root.after(200, self._tick)
        self.root.after(1500, self._keep_on_top)

    def _auto_layout(self, sw):
        """First run: right-align footsteps, stack timers under it, centre the toolbar."""
        pcs = self.cfg["panels"]
        if not any(pc.get("auto") for pc in pcs.values()):
            return
        self.root.update_idletasks()
        fw = self.panels["footsteps"].win
        tw = self.panels["timers"].win
        right_w = max(fw.winfo_reqwidth(), tw.winfo_reqwidth())
        place = {}
        if pcs["footsteps"].get("auto"):
            place["footsteps"] = (sw - right_w - 20, 20)
        if pcs["timers"].get("auto"):
            fx, fy = place.get("footsteps", (pcs["footsteps"]["x"], pcs["footsteps"]["y"]))
            place["timers"] = (fx, fy + fw.winfo_reqheight() + 12)
        if pcs["toolbar"].get("auto"):
            place["toolbar"] = ((sw - self.toolbar.win.winfo_reqwidth()) // 2, 10)
        if pcs["controls"].get("auto"):
            ty = place.get("toolbar", (0, pcs["toolbar"]["y"]))[1]
            place["controls"] = ((sw - self.controls.win.winfo_reqwidth()) // 2,
                                 ty + self.toolbar.win.winfo_reqheight() + 12)
        extra = {"toolbar": self.toolbar.win, "controls": self.controls.win}
        for key, (x, y) in place.items():
            win = extra[key] if key in extra else self.panels[key].win
            win.geometry(f"+{x}+{y}")
            pcs[key]["x"], pcs[key]["y"] = x, y
        for pc in pcs.values():
            pc.pop("auto", None)
        save_config(self.cfg)

    def opacity_for(self, key):
        return float(self.cfg["map_opacity"] if key == "map" else self.cfg["opacity"])

    # ---------------- visibility ----------------
    def _sync_visibility(self):
        for key, p in self.panels.items():
            want = self.all_visible and self.cfg["panels"][key]["visible"]
            if want and not p.shown:
                p.show()
            elif not want and p.shown:
                p.hide()
        for p, want in ((self.toolbar, self.edit_mode),
                        (self.controls, self.edit_mode and self.controls_open),
                        (self.tells, self.edit_mode and self.cfg["panels"]["tells"]["visible"])):
            if want and not p.shown:
                p.show()
            elif not want and p.shown:
                p.hide()

    def _all_windows(self):
        return list(self.panels.values()) + [self.toolbar, self.controls, self.tells]

    def set_panel_visible(self, key, visible):
        self.cfg["panels"][key]["visible"] = visible
        save_config(self.cfg)
        self._sync_visibility()
        self.render()

    def set_map(self, map_id):
        if self.cfg.get("selected_map") != map_id:
            self.cfg["selected_map"] = map_id
            save_config(self.cfg)
            self.render()

    def _ours(self, hwnd):
        return hwnd in {p.hwnd for p in self._all_windows()}

    def set_edit_mode(self, on):
        if on == self.edit_mode:
            return
        if on:
            fg = user32.GetForegroundWindow()
            if fg and not self._ours(fg):
                self.game_hwnd = fg
        self.edit_mode = on
        if not on:
            self.capturing = None
            self.bind_status = ""
            self.typing = False
            self.tells.stop()
            self.tells.mat_menu.close()
            self.panels["ghosts"].mode_menu.close()
        self._sync_visibility()
        for p in self._all_windows():
            if p.shown:
                p.apply_style()
        if on:
            user32.ClipCursor(None)
            # Taking focus makes the game release its mouse lock.
            self.root.after(30, lambda: force_foreground(self.toolbar.hwnd))
        else:
            for p in self.panels.values():
                p._drag_end(None)
            if self.game_hwnd:
                self.root.after(30, lambda: force_foreground(self.game_hwnd))

    def _keep_on_top(self):
        for p in self._all_windows():
            p.keep_on_top()
        for dd in (self.panels["ghosts"].mode_menu, self.tells.mat_menu):
            dd.raise_top()  # an open dropdown stays above the windows just re-raised
        self.root.after(1500, self._keep_on_top)

    # ---------------- input ----------------
    def click(self, action):
        if self.edit_mode:
            self.events.put((action, time.perf_counter()))

    def _bind_keys(self):
        self._held = set()
        self._rebuild_keymap()
        keyboard.hook(self._on_key)
        if mouse is not None:
            mouse.hook(self._on_mouse)

    def _on_mouse(self, e):
        # Runs on the mouse hook thread; only button events for side/middle buttons matter.
        if not isinstance(e, mouse.ButtonEvent) or e.button not in MOUSE_NAMES:
            return
        self._on_input(MOUSE_NAMES[e.button], e.event_type != mouse.UP)

    def _rebuild_keymap(self):
        hk = self.cfg["hotkeys"]
        keymap = {}
        for i, key in enumerate(hk["evidence"][:len(EVIDENCE)]):
            if key:
                keymap[key.lower()] = ("evidence", EVIDENCE[i])
        for bid, _label in BINDABLE:
            if not bid.startswith("evidence:") and hk.get(bid):
                keymap[hk[bid].lower()] = (bid,)
        self.keymap = keymap

    def _on_key(self, e):
        # Runs on the keyboard hook thread.
        self._on_input((e.name or "").lower(), e.event_type != keyboard.KEY_UP)

    def _on_input(self, name, down):
        if not name:
            return
        # the +/= key reports "=" unless shift is held; it counts as "+" when "=" itself isn't bound
        if name == "=" and not self.capturing and "=" not in self.keymap and "+" in self.keymap:
            name = "+"
        if not down:
            self._held.discard(name)
            return
        if name in self._held:
            return  # auto-repeat while held
        if self.capturing:
            self._held.add(name)
            self.events.put((("captured", name), time.perf_counter()))
            return
        if name not in self.keymap:
            return
        if self.typing and self.keymap[name] != ("edit_mode",):
            return
        self._held.add(name)
        self.events.put((self.keymap[name], time.perf_counter()))

    def _assign_bind(self, bid, key):
        hk = self.cfg["hotkeys"]
        label = dict(BINDABLE)[bid]
        moved = []
        if key:
            for other, other_label in BINDABLE:
                if other != bid and get_bind(hk, other).lower() == key:
                    set_bind(hk, other, "")
                    moved.append(other_label)
        set_bind(hk, bid, key)
        save_config(self.cfg)
        self._rebuild_keymap()
        if not key:
            self.bind_status = f"{label}: unbound"
        elif moved:
            self.bind_status = f"{label} → {key.upper()}  (removed it from: {', '.join(moved)})"
        else:
            self.bind_status = f"{label} → {key.upper()}"

    def _poll_events(self):
        changed = False
        while True:
            try:
                action, ts = self.events.get_nowait()
            except queue.Empty:
                break
            self._handle(action, ts)
            changed = True
        if changed:
            self.render()
        self.root.after(30, self._poll_events)

    def _handle(self, action, ts):
        kind = action[0]
        if kind == "evidence":
            ev = action[1]
            if self.n_evi == 0:
                return  # no evidence in Apocalypse
            self.evidence[ev] = (self.evidence[ev] + 1) % 3
        elif kind == "ghost":
            self.excluded.symmetric_difference_update({action[1]})
        elif kind == "tap":
            self._tap(ts)
        elif kind == "speed_filter":
            i = SPEED_FILTERS.index(self.speed_filter)
            self.speed_filter = SPEED_FILTERS[(i + 1) % len(SPEED_FILTERS)]
        elif kind == "los_filter":
            i = LOS_FILTERS.index(self.los_filter)
            self.los_filter = LOS_FILTERS[(i + 1) % len(LOS_FILTERS)]
        elif kind == "smudge_timer":
            self.smudge_start = None if self.smudge_start else ts
        elif kind == "cooldown_timer":
            self.cooldown_start = None if self.cooldown_start else ts
        elif kind == "hunt_timer":
            if self.hunt_start:       # hunt over: the cooldown starts by itself
                self.hunt_start, self.cooldown_start = None, ts
            else:
                self.hunt_start = ts
        elif kind == "sound_timer":
            self.sound_start = ts      # every press restarts it from the latest sound
        elif kind == "toggle_timer_shown":
            shown = self.cfg.setdefault("timers_shown", {})
            shown[action[1]] = not shown.get(action[1], True)
            save_config(self.cfg)
        elif kind in ("evidence_count", "set_evidence_count"):
            order = [3, 2, 1, 0]
            if kind == "set_evidence_count":
                self.n_evi = action[1]
            else:
                self.n_evi = order[(order.index(self.n_evi) + 1) % 4] if self.n_evi in order else 3
            self.cfg["evidence_count"] = self.n_evi
            save_config(self.cfg)
            if self.n_evi == 0:  # evidence list is hidden in Apocalypse: clear it
                self.evidence = {e: UNKNOWN for e in EVIDENCE}
        elif kind == "reset":
            self.evidence = {e: UNKNOWN for e in EVIDENCE}
            self.speed_filter = self.los_filter = None
            self.excluded.clear()
            self.taps = []
            self.tap_bpm = self.tap_speed = None
            self.smudge_start = self.cooldown_start = self.hunt_start = self.sound_start = None
        elif kind in ("ghost_text_size", "ghost_smaller", "ghost_bigger"):
            delta = action[1] if kind == "ghost_text_size" else (-0.1 if kind == "ghost_smaller" else 0.1)
            gp = self.panels["ghosts"]
            new = min(MAX_SCALE, max(GHOST_MIN_SCALE, round(gp.scale + delta, 1)))
            if new != gp.scale:
                gp.set_scale(new)
                gp._drag_end(None)
        elif kind in ("ghost_view", "set_ghost_view"):
            cur = self.cfg.get("ghost_view", "comfort")
            new = action[1] if kind == "set_ghost_view" else ("compact" if cur == "comfort" else "comfort")
            if new != cur:
                self.cfg["ghost_view"] = new
                save_config(self.cfg)
        elif kind == "toggle_visible":
            self.all_visible = not self.all_visible
            self._sync_visibility()
        elif kind == "edit_mode":
            self.set_edit_mode(not self.edit_mode)
        elif kind == "map_next":
            self.panels["map"].step(1)
        elif kind == "map_prev":
            self.panels["map"].step(-1)
        elif kind == "set_speed_percent":
            self.cfg["ghost_speed_percent"] = action[1]
            save_config(self.cfg)
            SPEED_SHOWN[0] = float(action[1]) / 100
            gp = self.panels["ghosts"]
            gp.view = None          # rebuild the cards with the new speeds
            gp._build_cards()
            if self.tells.selected:
                name, self.tells.selected = self.tells.selected, None
                self.tells._pick(name)
            if self.tap_bpm is not None:
                self.tap_speed = bpm_to_speed(self.tap_bpm, float(action[1]))
        elif kind == "toggle_tells":
            pc = self.cfg["panels"]["tells"]
            pc["visible"] = not pc["visible"]
            if not pc["visible"]:
                self.tells.stop()
                self.typing = False
            save_config(self.cfg)
            self._sync_visibility()
        elif kind == "play_steps":
            self.tells.play(action[1])
        elif kind == "stop_steps":
            self.tells.stop()
        elif kind == "footstep_material":
            self.tells.material = action[1]
            self.cfg["footstep_material"] = action[1]
            save_config(self.cfg)
            if self.tells.playing is not None:
                self.tells.play(self.tells.playing)
        elif kind == "toggle_controls":
            self.controls_open = not self.controls_open
            self.capturing = None
            self._sync_visibility()
        elif kind == "start_capture":
            self.capturing = None if self.capturing == action[1] else action[1]
            self.bind_status = ""
        elif kind == "captured":
            bid, self.capturing = self.capturing, None
            if bid is None:
                return
            if action[1] == "esc":
                self.bind_status = "Cancelled"
            else:
                self._assign_bind(bid, action[1])
        elif kind == "clear_bind":
            self.capturing = None
            self._assign_bind(action[1], "")
        elif kind == "reset_binds":
            self.capturing = None
            self.cfg["hotkeys"] = json.loads(json.dumps(DEFAULT_CONFIG["hotkeys"]))
            save_config(self.cfg)
            self._rebuild_keymap()
            self.bind_status = "All controls reset to defaults"
        elif kind == "quit":
            self.quit()

    def _tap(self, ts):
        if self.taps and ts - self.taps[-1] > 5.0:
            self.taps = []
        self.taps.append(ts)
        self.taps = self.taps[-24:]
        if len(self.taps) >= 3:
            bpms = [60.0 / (b - a) for a, b in zip(self.taps, self.taps[1:]) if b > a]
            recent = bpms[-5:]
            self.tap_bpm = sum(recent) / len(recent)
            self.tap_speed = bpm_to_speed(self.tap_bpm, float(self.cfg["ghost_speed_percent"]))
        else:
            self.tap_bpm = self.tap_speed = None

    # ---------------- filtering ----------------
    def speed_match(self, g):
        return self.tap_speed is not None and speed_matches(g, self.tap_speed, float(self.cfg["speed_tolerance"]),
                                                            self.ghosts)

    def candidates(self):
        found = [e for e, s in self.evidence.items() if s == FOUND]
        ruled = [e for e, s in self.evidence.items() if s == RULED_OUT]
        out = []
        for g in self.ghosts:
            if not evidence_keeps(g, found, ruled, self.n_evi):
                continue
            if self.los_filter is not None and g["name"] != "The Mimic" and g["has_los"] != self.los_filter:
                continue
            sf = self.speed_filter
            if sf in ("Slow", "Normal", "Fast") and sf not in speed_categories(g):
                continue
            if sf == "Tapped" and self.tap_speed is not None and not self.speed_match(g):
                continue
            out.append(g)
        return out

    # ---------------- loop ----------------
    def render(self):
        for p in self.panels.values():
            p.render()
        self.toolbar.render()
        self.controls.render()
        self.tells.render()

    def _tick(self):
        if self.panels["timers"].shown:
            self.panels["timers"].render()
        # A tap burst that never reached a speed goes stale after 5s; a measured
        # speed stays on screen until the next burst starts.
        if self.taps and self.tap_speed is None and time.perf_counter() - self.taps[-1] > 5.0:
            self.taps = []
            self.render()
        self.root.after(200, self._tick)

    def _unhook(self):
        for unhook in (keyboard.unhook_all, getattr(mouse, "unhook_all", None)):
            try:
                if unhook:
                    unhook()
            except Exception:
                pass

    def quit(self):
        self._unhook()
        if self.game_hwnd:
            force_foreground(self.game_hwnd)
        self.root.destroy()

    def run(self):
        try:
            self.root.mainloop()
        finally:
            self._unhook()


if __name__ == "__main__":
    App().run()

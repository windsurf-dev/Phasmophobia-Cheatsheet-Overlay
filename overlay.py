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
import tkinter as tk
import tkinter.font as tkfont

try:
    import keyboard
except ImportError:
    print("Missing dependency: run  python -m pip install keyboard pillow")
    sys.exit(1)
try:
    from PIL import Image, ImageTk
except ImportError:
    Image = ImageTk = None

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
GHOSTS_PATH = os.path.join(APP_DIR, "ghosts.json")
MAPS_DIR = os.path.join(APP_DIR, "maps")

EVIDENCE = ["EMF 5", "Spirit Box", "Ultraviolet", "Ghost Orbs", "Writing", "Freezing", "DOTs"]
SHORT = {"EMF 5": "EMF", "Spirit Box": "BOX", "Ultraviolet": "UV", "Ghost Orbs": "ORBS",
         "Writing": "WRIT", "Freezing": "FRZ", "DOTs": "DOTS"}
BASE_SPEED = 1.7
LOS_MULT = 1.65
UNKNOWN, FOUND, RULED_OUT = 0, 1, 2
SPEED_FILTERS = [None, "Slow", "Normal", "Fast", "Tapped"]
LOS_FILTERS = [None, True, False]
MODE_NAMES = {3: "3 EVIDENCE", 2: "NIGHTMARE (2)", 1: "INSANITY (1)", 0: "APOCALYPSE (0)"}
PANEL_TITLES = {"ghosts": "GHOSTS", "footsteps": "FOOTSTEPS", "timers": "TIMERS", "map": "MAP"}

DEFAULT_CONFIG = {
    "hotkeys": {
        "evidence": ["f1", "f2", "f3", "f4", "f5", "f6", "f7"],
        "tap": "f8",
        "speed_filter": "f9",
        "los_filter": "f10",
        "smudge_timer": "f11",
        "cooldown_timer": "page up",
        "evidence_count": "page down",
        "reset": "end",
        "toggle_visible": "home",
        "edit_mode": "insert",
        "map_next": "",
        "map_prev": "",
    },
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


def speed_matches(g, ms, tol):
    if g["name"] == "The Mimic":
        return True
    sp = g["speeds"]
    los = LOS_MULT if g["has_los"] else 1.0
    if g["speed_kind"] == "range" and len(sp) >= 2:
        spans = [(sp[0], sp[1] * los)]
    else:
        spans = [(s, s * los) for s in sp]
    return any(lo - tol <= ms <= hi + tol for lo, hi in spans)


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
# --------------------------------------------------------------------------- #
class Panel:
    resizable = False

    def __init__(self, app, key, title):
        self.app = app
        self.key = key
        pc = app.cfg["panels"][key]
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
        self.title = tk.Label(bar, text=title, bg=BG, fg=ACCENT, font=app.f_title)
        self.title.pack(side="left")
        self.subtitle = tk.Label(bar, text="", bg=BG, fg=DIM, font=app.f_small)
        self.subtitle.pack(side="left", padx=(10, 0))
        self.hide_btn = tk.Label(bar, text=" — ", bg=BG2, fg=FG, font=app.f_bold, cursor="hand2")
        self.hide_btn.bind("<Button-1>", lambda _e: app.set_panel_visible(self.key, False))
        for wid in (bar, self.title, self.subtitle):
            wid.bind("<ButtonPress-1>", self._drag_start)
            wid.bind("<B1-Motion>", self._drag_move)
            wid.bind("<ButtonRelease-1>", self._drag_end)

        self.body = tk.Frame(self.frame, bg=BG)
        self.body.pack(fill="both", expand=True)

        if self.resizable:
            self.grip = tk.Label(self.frame, text="◢", bg=BG, fg=GOLD, font=app.f_title, cursor="size_nw_se")
            self.grip.bind("<ButtonPress-1>", self._resize_start)
            self.grip.bind("<B1-Motion>", self._resize_move)
            self.grip.bind("<ButtonRelease-1>", self._drag_end)

        self.build()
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
        self.hwnd = int(self.win.wm_frame(), 16)
        self.apply_style()
        self.shown = True

    def hide(self):
        self.win.withdraw()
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
            if self.resizable:
                self.grip.place(relx=1.0, rely=1.0, anchor="se")
        else:
            self.win.configure(bg=BORDER)
            self.hide_btn.pack_forget()
            if self.resizable:
                self.grip.place_forget()

    def keep_on_top(self):
        if self.shown:
            user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_FLAGS)

    # dragging / resizing (only possible in edit mode: otherwise click-through)
    def _drag_start(self, e):
        self._drag = (e.x_root - self.win.winfo_x(), e.y_root - self.win.winfo_y())

    def _drag_move(self, e):
        if self.app.edit_mode and getattr(self, "_drag", None):
            dx, dy = self._drag
            self.win.geometry(f"+{e.x_root - dx}+{e.y_root - dy}")

    def _resize_start(self, e):
        self._resize = (e.x_root, e.y_root, self.win.winfo_width(), self.win.winfo_height())

    def _resize_move(self, e):
        if self.app.edit_mode and getattr(self, "_resize", None):
            x0, y0, w0, h0 = self._resize
            w = max(320, w0 + e.x_root - x0)
            h = max(220, h0 + e.y_root - y0)
            self.win.geometry(f"{w}x{h}")

    def _drag_end(self, _e):
        pc = self.app.cfg["panels"][self.key]
        pc["x"], pc["y"] = self.win.winfo_x(), self.win.winfo_y()
        if self.resizable:
            pc["w"], pc["h"] = self.win.winfo_width(), self.win.winfo_height()
        save_config(self.app.cfg)
        self._drag = self._resize = None

    def clickable(self, widget, action):
        widget.bind("<Button-1>", lambda _e: self.app.click(action))


# --------------------------------------------------------------------------- #
# Ghosts / evidence window
# --------------------------------------------------------------------------- #
class GhostPanel(Panel):
    def build(self):
        app = self.app
        grid = tk.Frame(self.body, bg=BG)
        grid.pack(fill="x", pady=(6, 4))
        self.ev_labels = {}
        hk = app.cfg["hotkeys"]["evidence"]
        for i, e in enumerate(EVIDENCE):
            key = hk[i].upper() if i < len(hk) else ""
            lbl = tk.Label(grid, text=f"{key}  {SHORT[e]}", bg=BG2, fg=FG, font=app.f_norm,
                           padx=6, pady=3, width=9, anchor="w")
            lbl.grid(row=i // 4, column=i % 4, padx=2, pady=2, sticky="we")
            self.clickable(lbl, ("evidence", e))
            self.ev_labels[e] = lbl

        self.text = tk.Text(self.body, bg=BG, fg=FG, font=app.f_norm, bd=0, highlightthickness=0,
                            wrap="word", width=int(app.cfg["ghost_list_chars"]), height=4,
                            cursor="arrow", padx=0, pady=4)
        self.text.pack(fill="both", expand=True)
        t = self.text
        t.tag_configure("name", font=app.f_bold, foreground=FG)
        t.tag_configure("match", foreground=ACCENT)
        t.tag_configure("found", foreground=GREEN)
        t.tag_configure("ruled", foreground=RED, font=app.f_strike)
        t.tag_configure("guaranteed", foreground=GOLD)
        t.tag_configure("dim", foreground=DIM)
        t.tag_configure("small", font=app.f_small, foreground="#aab1ba", lmargin1=14, lmargin2=24)
        t.tag_configure("struck", font=app.f_strike, foreground=DIM)
        t.tag_configure("warn", foreground=RED)

    def render(self):
        app = self.app
        cands = app.candidates()
        live = [g for g in cands if g["name"] not in app.excluded]
        self.subtitle.config(text=f"{MODE_NAMES.get(app.n_evi, '')}  ·  {len(live)} left")

        for e, lbl in self.ev_labels.items():
            s = app.evidence[e]
            disabled = app.n_evi == 0 and e != "Ghost Orbs"
            if s == FOUND:
                lbl.config(bg="#173b22", fg=GREEN, font=app.f_bold)
            elif s == RULED_OUT:
                lbl.config(bg="#3b1717", fg=RED, font=app.f_strike)
            else:
                lbl.config(bg=BG2, fg=DIM if disabled else FG, font=app.f_norm)

        t = self.text
        t.config(state="normal")
        t.delete("1.0", "end")
        for tag in t.tag_names():
            if tag.startswith("g:"):
                t.tag_delete(tag)

        found = {e for e, s in app.evidence.items() if s == FOUND}
        ruled = {e for e, s in app.evidence.items() if s == RULED_OUT}
        crossed = [g for g in cands if g["name"] in app.excluded]

        def gtag(name):
            tag = "g:" + name
            t.tag_bind(tag, "<Button-1>", lambda _e, n=name: app.click(("ghost", n)))
            return tag

        def name_tags(g):
            base = ("name", gtag(g["name"]))
            return base + ("match",) if app.speed_match(g) else base

        if not live:
            t.insert("end", "No ghost matches. Check your evidence.\n", "warn")
        elif len(live) > int(app.cfg["detail_threshold"]):
            for i, g in enumerate(live):
                t.insert("end", g["name"], name_tags(g))
                if i < len(live) - 1:
                    t.insert("end", "  ·  ", "dim")
            t.insert("end", "\n")
        else:
            for g in live:
                t.insert("end", g["name"], name_tags(g))
                t.insert("end", "   ")
                for e in g["evidence"]:
                    if e in found:
                        tag = "found"
                    elif e in ruled:
                        tag = "ruled"
                    elif app.n_evi < 3 and e == g.get("nightmare_evidence"):
                        tag = "guaranteed"
                    else:
                        tag = "dim"
                    t.insert("end", SHORT[e], tag)
                    t.insert("end", " ")
                los = "" if g["has_los"] else " · no LOS"
                t.insert("end", f"\n   hunt {'/'.join(g['hunt_sanity'])} · {g['speed']}{los}\n", "dim")
                if len(live) <= 3:
                    for tell in g["tells"][:5]:
                        t.insert("end", f"• {tell}\n", "small")

        if crossed:
            t.insert("end", "\n")
            for g in crossed:
                t.insert("end", g["name"], ("struck", gtag(g["name"])))
                t.insert("end", "  ")

        t.update_idletasks()
        if t.winfo_width() > 10:
            lines = t.count("1.0", "end-1c", "displaylines")
            lines = (lines[0] if isinstance(lines, tuple) else lines) or 1
        else:
            lines = int(t.index("end-1c").split(".")[0])
        t.config(height=max(1, min(lines, 45)), state="disabled")


# --------------------------------------------------------------------------- #
# Footsteps window
# --------------------------------------------------------------------------- #
class FootstepPanel(Panel):
    def build(self):
        app = self.app
        row = tk.Frame(self.body, bg=BG)
        row.pack(fill="x", pady=(4, 0))
        self.speed = tk.Label(row, text="–.–", bg=BG, fg=ACCENT, font=app.f_huge, width=5, anchor="w")
        self.speed.pack(side="left")
        side = tk.Frame(row, bg=BG)
        side.pack(side="left", fill="x", padx=(6, 0))
        tk.Label(side, text="m/s", bg=BG, fg=DIM, font=app.f_norm, anchor="w").pack(fill="x")
        self.bpm = tk.Label(side, text="", bg=BG, fg=FG, font=app.f_norm, anchor="w")
        self.bpm.pack(fill="x")
        self.dots = tk.Label(self.body, text="", bg=BG, fg=ACCENT, font=app.f_bold, anchor="w")
        self.dots.pack(fill="x")
        self.hint = tk.Label(self.body, text="", bg=BG, fg=DIM, font=app.f_small, anchor="w", justify="left")
        self.hint.pack(fill="x")
        self.speed_f = tk.Label(self.body, text="", bg=BG2, fg=FG, font=app.f_norm, anchor="w", padx=6, pady=2)
        self.speed_f.pack(fill="x", pady=(6, 2))
        self.los_f = tk.Label(self.body, text="", bg=BG2, fg=FG, font=app.f_norm, anchor="w", padx=6, pady=2)
        self.los_f.pack(fill="x", pady=2)
        self.clickable(self.speed_f, ("speed_filter",))
        self.clickable(self.los_f, ("los_filter",))

    def render(self):
        app = self.app
        hk = app.cfg["hotkeys"]
        pct = float(app.cfg["ghost_speed_percent"])
        self.subtitle.config(text=f"ghost speed {pct:.0f}%")
        if app.tap_speed is not None:
            self.speed.config(text=f"{app.tap_speed:.2f}", fg=ACCENT)
            self.bpm.config(text=f"{app.tap_bpm:.0f} bpm · {len(app.taps)} taps")
            n = sum(1 for g in app.candidates() if app.speed_match(g))
            self.hint.config(text=f"{n} candidate ghost{'s' if n != 1 else ''} can move at this speed")
        else:
            self.speed.config(text="–.–", fg=DIM)
            self.bpm.config(text="keep tapping…" if app.taps else "")
            self.hint.config(text=f"Tap {hk['tap'].upper()} on every footstep (resets after 5s)")
        self.dots.config(text="● " * min(len(app.taps), 16))
        sf = app.speed_filter or "any"
        self.speed_f.config(text=f"[{hk['speed_filter'].upper()}] Speed filter: {sf}",
                            fg=GOLD if app.speed_filter else FG)
        lf = {None: "any", True: "speeds up in LOS", False: "no LOS speed-up"}[app.los_filter]
        self.los_f.config(text=f"[{hk['los_filter'].upper()}] LOS: {lf}",
                          fg=GOLD if app.los_filter is not None else FG)


# --------------------------------------------------------------------------- #
# Timers window
# --------------------------------------------------------------------------- #
class TimerPanel(Panel):
    BAR_W = 340

    def build(self):
        app = self.app
        hk = app.cfg["hotkeys"]
        self.rows = {}
        for key, label, hot in (("smudge", "Smudge", hk["smudge_timer"]),
                                ("cooldown", "Hunt cooldown", hk["cooldown_timer"])):
            box = tk.Frame(self.body, bg=BG)
            box.pack(fill="x", pady=(6, 2))
            top = tk.Frame(box, bg=BG)
            top.pack(fill="x")
            name = tk.Label(top, text=f"[{hot.upper()}] {label}", bg=BG, fg=FG, font=app.f_bold, anchor="w")
            name.pack(side="left")
            val = tk.Label(top, text="idle", bg=BG, fg=DIM, font=app.f_big, anchor="e")
            val.pack(side="right")
            bar = tk.Canvas(box, width=self.BAR_W, height=14, bg=BG2, highlightthickness=0)
            bar.pack(fill="x", pady=(2, 0))
            note = tk.Label(box, text="", bg=BG, fg=DIM, font=app.f_small, anchor="w")
            note.pack(fill="x")
            action = ("smudge_timer",) if key == "smudge" else ("cooldown_timer",)
            for wdg in (name, val, bar):
                self.clickable(wdg, action)
            self.rows[key] = (val, bar, note)

    def _bar(self, canvas, frac, marks, color):
        canvas.delete("all")
        w = max(canvas.winfo_width(), self.BAR_W)
        canvas.create_rectangle(0, 0, w * max(0.0, min(frac, 1.0)), 14, fill=color, width=0)
        for m in marks:
            canvas.create_line(w * m, 0, w * m, 14, fill="#000000", width=2)

    def render(self):
        app = self.app
        now = time.perf_counter()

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

        self.listbox = tk.Listbox(self.body, bg=BG2, fg=FG, font=app.f_small, bd=0, highlightthickness=0,
                                  selectbackground="#2c4a5a", selectforeground=ACCENT, activestyle="none",
                                  width=26, exportselection=False)
        for m in self.maps:
            self.listbox.insert("end", f"{m['size']}  {m['name']}")
        self.listbox.bind("<<ListboxSelect>>", self._on_select)
        self.image = tk.Label(self.body, bg=BG, fg=DIM, font=app.f_norm)
        self.image.pack(side="left", fill="both", expand=True)
        self.image.bind("<Configure>", lambda _e: self._schedule())
        self.credit = tk.Label(self.frame, text="map art: Fantismal / Zero-Network", bg=BG, fg=DIM,
                               font=app.f_tiny, anchor="e")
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
    def build(self):
        app = self.app
        self.title.config(fg=GOLD)
        hk = app.cfg["hotkeys"]
        self.subtitle.config(text=f"mouse unlocked · {hk['edit_mode'].upper()} to return to the game")
        row = tk.Frame(self.body, bg=BG)
        row.pack(fill="x", pady=(6, 0))
        self.toggles = {}
        for key, title in PANEL_TITLES.items():
            b = tk.Label(row, text=title, bg=BG2, fg=FG, font=app.f_bold, padx=10, pady=4, cursor="hand2")
            b.pack(side="left", padx=(0, 4))
            b.bind("<Button-1>", lambda _e, k=key: app.set_panel_visible(k, not app.cfg["panels"][k]["visible"]))
            self.toggles[key] = b
        tk.Frame(row, bg=BG, width=14).pack(side="left")
        self.mode_btn = tk.Label(row, text="", bg=BG2, fg=FG, font=app.f_norm, padx=8, pady=4, cursor="hand2")
        self.mode_btn.pack(side="left", padx=(0, 4))
        self.clickable(self.mode_btn, ("evidence_count",))
        for text, action, color in (("Reset round", ("reset",), FG), ("Quit", ("quit",), RED)):
            b = tk.Label(row, text=text, bg=BG2, fg=color, font=app.f_norm, padx=8, pady=4, cursor="hand2")
            b.pack(side="left", padx=(0, 4))
            self.clickable(b, action)
        tk.Label(self.body, text="Drag a window by its title · — hides it · ◢ resizes the map · "
                                 "click evidence, ghosts, filters or timers to change them",
                 bg=BG, fg=DIM, font=app.f_small, anchor="w").pack(fill="x", pady=(6, 0))

    def render(self):
        for key, b in self.toggles.items():
            on = self.app.cfg["panels"][key]["visible"]
            b.config(bg="#173b22" if on else BG2, fg=GREEN if on else DIM)
        self.mode_btn.config(text=f"Evidence: {MODE_NAMES.get(self.app.n_evi, '')}")


# --------------------------------------------------------------------------- #
# App
# --------------------------------------------------------------------------- #
class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.cfg = load_config(sw, sh)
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
        self.edit_mode = False
        self.all_visible = True
        self.game_hwnd = None

        fs = int(self.cfg["font_size"])
        fam = "Segoe UI"
        self.f_tiny = tkfont.Font(family=fam, size=max(fs - 4, 7))
        self.f_small = tkfont.Font(family=fam, size=max(fs - 2, 8))
        self.f_norm = tkfont.Font(family=fam, size=fs)
        self.f_bold = tkfont.Font(family=fam, size=fs, weight="bold")
        self.f_strike = tkfont.Font(family=fam, size=fs, overstrike=1)
        self.f_title = tkfont.Font(family=fam, size=fs + 1, weight="bold")
        self.f_big = tkfont.Font(family=fam, size=fs + 7, weight="bold")
        self.f_huge = tkfont.Font(family=fam, size=fs + 20, weight="bold")

        self.panels = {
            "ghosts": GhostPanel(self, "ghosts", "GHOSTS"),
            "footsteps": FootstepPanel(self, "footsteps", "FOOTSTEPS"),
            "timers": TimerPanel(self, "timers", "TIMERS"),
            "map": MapPanel(self, "map", "MAP"),
        }
        self.toolbar = ToolbarPanel(self, "toolbar", "PHASMO OVERLAY · EDIT MODE")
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
        for key, (x, y) in place.items():
            win = self.toolbar.win if key == "toolbar" else self.panels[key].win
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
        if self.edit_mode and not self.toolbar.shown:
            self.toolbar.show()
        elif not self.edit_mode and self.toolbar.shown:
            self.toolbar.hide()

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
        return hwnd in {p.hwnd for p in self.panels.values()} | {self.toolbar.hwnd}

    def set_edit_mode(self, on):
        if on == self.edit_mode:
            return
        if on:
            fg = user32.GetForegroundWindow()
            if fg and not self._ours(fg):
                self.game_hwnd = fg
        self.edit_mode = on
        self._sync_visibility()
        for p in list(self.panels.values()) + [self.toolbar]:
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
        for p in list(self.panels.values()) + [self.toolbar]:
            p.keep_on_top()
        self.root.after(1500, self._keep_on_top)

    # ---------------- input ----------------
    def click(self, action):
        if self.edit_mode:
            self.events.put((action, time.perf_counter()))

    def _bind_keys(self):
        hk = self.cfg["hotkeys"]
        self.keymap = {}
        for i, key in enumerate(hk["evidence"][:len(EVIDENCE)]):
            if key:
                self.keymap[key.lower()] = ("evidence", EVIDENCE[i])
        for action in ("tap", "speed_filter", "los_filter", "smudge_timer", "cooldown_timer",
                       "evidence_count", "reset", "toggle_visible", "edit_mode", "map_next", "map_prev"):
            if hk.get(action):
                self.keymap[hk[action].lower()] = (action,)
        self._held = set()
        keyboard.hook(self._on_key)

    def _on_key(self, e):
        name = (e.name or "").lower()
        if name not in self.keymap:
            return
        if e.event_type == keyboard.KEY_UP:
            self._held.discard(name)
            return
        if name in self._held:
            return
        self._held.add(name)
        self.events.put((self.keymap[name], time.perf_counter()))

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
            if self.n_evi == 0 and ev != "Ghost Orbs":
                return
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
        elif kind == "evidence_count":
            order = [3, 2, 1, 0]
            self.n_evi = order[(order.index(self.n_evi) + 1) % 4] if self.n_evi in order else 3
            self.cfg["evidence_count"] = self.n_evi
            save_config(self.cfg)
            if self.n_evi == 0:
                for e in EVIDENCE:
                    if e != "Ghost Orbs":
                        self.evidence[e] = UNKNOWN
        elif kind == "reset":
            self.evidence = {e: UNKNOWN for e in EVIDENCE}
            self.speed_filter = self.los_filter = None
            self.excluded.clear()
            self.taps = []
            self.tap_bpm = self.tap_speed = None
            self.smudge_start = self.cooldown_start = None
        elif kind == "toggle_visible":
            self.all_visible = not self.all_visible
            self._sync_visibility()
        elif kind == "edit_mode":
            self.set_edit_mode(not self.edit_mode)
        elif kind == "map_next":
            self.panels["map"].step(1)
        elif kind == "map_prev":
            self.panels["map"].step(-1)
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
        return self.tap_speed is not None and speed_matches(g, self.tap_speed, float(self.cfg["speed_tolerance"]))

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

    def _tick(self):
        if self.panels["timers"].shown:
            self.panels["timers"].render()
        # A tap burst that never reached a speed goes stale after 5s; a measured
        # speed stays on screen until the next burst starts.
        if self.taps and self.tap_speed is None and time.perf_counter() - self.taps[-1] > 5.0:
            self.taps = []
            self.render()
        self.root.after(200, self._tick)

    def quit(self):
        keyboard.unhook_all()
        if self.game_hwnd:
            force_foreground(self.game_hwnd)
        self.root.destroy()

    def run(self):
        try:
            self.root.mainloop()
        finally:
            try:
                keyboard.unhook_all()
            except Exception:
                pass


if __name__ == "__main__":
    App().run()

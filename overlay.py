"""Phasmo Overlay - an always-on-top ghost tracker driven by global hotkeys.

Modelled on tybayn's Unofficial Phasmophobia Cheat Sheet: mark evidence, tap
footsteps to measure ghost speed, filter by speed / line-of-sight, and run
smudge and hunt-cooldown timers, all without leaving the game window.

Run the game in Borderless Windowed mode so the overlay can draw on top.
"""
import ctypes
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
    print("Missing dependency: run  python -m pip install keyboard")
    sys.exit(1)

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
GHOSTS_PATH = os.path.join(APP_DIR, "ghosts.json")

EVIDENCE = ["EMF 5", "Spirit Box", "Ultraviolet", "Ghost Orbs", "Writing", "Freezing", "DOTs"]
SHORT = {"EMF 5": "EMF", "Spirit Box": "BOX", "Ultraviolet": "UV", "Ghost Orbs": "ORBS",
         "Writing": "WRIT", "Freezing": "FRZ", "DOTs": "DOTS"}
BASE_SPEED = 1.7
LOS_MULT = 1.65
UNKNOWN, FOUND, RULED_OUT = 0, 1, 2
SPEED_FILTERS = [None, "Slow", "Normal", "Fast", "Tapped"]
LOS_FILTERS = [None, True, False]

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
    },
    "evidence_count": 3,
    "ghost_speed_percent": 100,
    "speed_tolerance": 0.1,
    "opacity": 0.9,
    "x": 30,
    "y": 30,
    "width_chars": 46,
    "font_size": 10,
    "detail_threshold": 8,
}

BG = "#101317"
FG = "#d3d7dd"
DIM = "#6b727c"
GREEN = "#4cd964"
RED = "#ff5c5c"
ACCENT = "#9ae0f7"
GOLD = "#f2c94c"


# --------------------------------------------------------------------------- #
# Config / data
# --------------------------------------------------------------------------- #
def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                user = json.load(f)
            hk = user.pop("hotkeys", {})
            cfg.update(user)
            cfg["hotkeys"].update(hk)
        except (OSError, ValueError) as e:
            print(f"Could not read config.json ({e}); using defaults")
    save_config(cfg)
    return cfg


def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


def parse_speed(text):
    """Return (kind, values): kind 'range' for 'a - b', else 'set' of discrete speeds."""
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

    # Nightmare (2) / Insanity (1)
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
    """Can this ghost produce the measured footstep speed (incl. LOS speed-up)?"""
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
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x20
WS_EX_TOOLWINDOW = 0x80
WS_EX_LAYERED = 0x80000
WS_EX_NOACTIVATE = 0x08000000
HWND_TOPMOST = -1
SWP_FLAGS = 0x0001 | 0x0002 | 0x0010  # NOSIZE | NOMOVE | NOACTIVATE

user32.GetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_uint]

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except (AttributeError, OSError):
    pass


# --------------------------------------------------------------------------- #
# Overlay
# --------------------------------------------------------------------------- #
class Overlay:
    def __init__(self):
        self.cfg = load_config()
        self.ghosts = load_ghosts()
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
        self.visible = True

        self._build_ui()
        self._bind_keys()
        self.render()
        self.root.after(100, self.render)  # re-measure once the window is mapped
        self.root.after(30, self._poll_events)
        self.root.after(250, self._tick)
        self.root.after(2000, self._keep_on_top)

    # ---------------- UI ----------------
    def _build_ui(self):
        c = self.cfg
        r = self.root = tk.Tk()
        r.title("Phasmo Overlay")
        r.overrideredirect(True)
        r.attributes("-topmost", True)
        r.attributes("-alpha", float(c["opacity"]))
        r.configure(bg=BG)
        r.geometry(f"+{int(c['x'])}+{int(c['y'])}")

        fs = int(c["font_size"])
        self.f_norm = tkfont.Font(family="Segoe UI", size=fs)
        self.f_bold = tkfont.Font(family="Segoe UI", size=fs, weight="bold")
        self.f_small = tkfont.Font(family="Segoe UI", size=max(fs - 1, 7))
        self.f_strike = tkfont.Font(family="Segoe UI", size=fs, overstrike=1)
        self.f_title = tkfont.Font(family="Segoe UI", size=fs + 1, weight="bold")

        outer = tk.Frame(r, bg=BG, padx=8, pady=6, highlightthickness=1, highlightbackground="#2a3038")
        outer.pack(fill="both", expand=True)
        self.outer = outer

        top = tk.Frame(outer, bg=BG)
        top.pack(fill="x")
        self.header = tk.Label(top, bg=BG, fg=ACCENT, font=self.f_title, anchor="w")
        self.header.pack(side="left", fill="x", expand=True)
        self.close_btn = tk.Label(top, text=" ✕ ", bg=BG, fg=RED, font=self.f_title, cursor="hand2")
        self.close_btn.bind("<Button-1>", lambda _e: self.root.destroy() if self.edit_mode else None)
        for w in (self.header, outer):
            w.bind("<ButtonPress-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)
            w.bind("<ButtonRelease-1>", self._drag_end)

        grid = tk.Frame(outer, bg=BG)
        grid.pack(fill="x", pady=(4, 2))
        self.ev_labels = {}
        hk = c["hotkeys"]["evidence"]
        for i, e in enumerate(EVIDENCE):
            key = hk[i].upper() if i < len(hk) else ""
            lbl = tk.Label(grid, text=f"{key} {SHORT[e]}", bg="#1a1f26", fg=FG, font=self.f_norm,
                           padx=4, pady=1, width=8, anchor="w")
            lbl.grid(row=i // 4, column=i % 4, padx=1, pady=1, sticky="we")
            lbl.bind("<Button-1>", lambda _e, ev=e: self._click(("evidence", ev)))
            self.ev_labels[e] = lbl

        self.steps = tk.Label(outer, bg=BG, fg=FG, font=self.f_norm, anchor="w", justify="left")
        self.steps.pack(fill="x")
        self.filters = tk.Label(outer, bg=BG, fg=DIM, font=self.f_small, anchor="w")
        self.filters.pack(fill="x")
        self.timers = tk.Label(outer, bg=BG, fg=FG, font=self.f_norm, anchor="w", justify="left")
        self.timers.pack(fill="x")

        self.text = tk.Text(outer, bg=BG, fg=FG, font=self.f_norm, bd=0, highlightthickness=0,
                            wrap="word", width=int(c["width_chars"]), height=4, cursor="arrow",
                            padx=0, pady=4)
        self.text.pack(fill="both", expand=True)
        t = self.text
        t.tag_configure("name", font=self.f_bold, foreground=FG)
        t.tag_configure("match", foreground=ACCENT)
        t.tag_configure("found", foreground=GREEN)
        t.tag_configure("ruled", foreground=RED, font=self.f_strike)
        t.tag_configure("guaranteed", foreground=GOLD)
        t.tag_configure("dim", foreground=DIM)
        t.tag_configure("small", font=self.f_small, foreground="#aab1ba", lmargin1=10, lmargin2=18)
        t.tag_configure("struck", font=self.f_strike, foreground=DIM)
        t.tag_configure("warn", foreground=RED)

        self.help = tk.Label(outer, bg=BG, fg=DIM, font=self.f_small, anchor="w", justify="left")

        r.update_idletasks()
        self.hwnd = int(r.wm_frame(), 16)
        self._apply_window_style()

    def _apply_window_style(self):
        style = user32.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        style |= WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        if self.edit_mode:
            style &= ~WS_EX_TRANSPARENT
        else:
            style |= WS_EX_TRANSPARENT
        user32.SetWindowLongW(self.hwnd, GWL_EXSTYLE, style)
        # Re-apply alpha: changing the layered style can reset it.
        self.root.attributes("-alpha", float(self.cfg["opacity"]))

    def _keep_on_top(self):
        if self.visible:
            user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_FLAGS)
        self.root.after(2000, self._keep_on_top)

    # dragging (edit mode only - otherwise the window is click-through)
    def _drag_start(self, e):
        self._drag = (e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y())

    def _drag_move(self, e):
        if self.edit_mode and getattr(self, "_drag", None):
            dx, dy = self._drag
            self.root.geometry(f"+{e.x_root - dx}+{e.y_root - dy}")

    def _drag_end(self, _e):
        if self.edit_mode:
            self.cfg["x"], self.cfg["y"] = self.root.winfo_x(), self.root.winfo_y()
            save_config(self.cfg)
        self._drag = None

    def _click(self, action):
        if self.edit_mode:
            self.events.put((action, time.perf_counter()))

    # ---------------- hotkeys ----------------
    def _bind_keys(self):
        hk = self.cfg["hotkeys"]
        self.keymap = {}
        for i, key in enumerate(hk["evidence"][:len(EVIDENCE)]):
            self.keymap[key.lower()] = ("evidence", EVIDENCE[i])
        for action in ("tap", "speed_filter", "los_filter", "smudge_timer", "cooldown_timer",
                       "evidence_count", "reset", "toggle_visible", "edit_mode"):
            if hk.get(action):
                self.keymap[hk[action].lower()] = (action,)
        self._held = set()
        keyboard.hook(self._on_key)

    def _on_key(self, e):
        # Runs on the keyboard hook thread. Single-key bindings fire even while
        # movement keys are held, and auto-repeat is ignored.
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
                return  # 0-evidence: only the Mimic's orbs can show
            self.evidence[ev] = (self.evidence[ev] + 1) % 3
        elif kind == "ghost":
            name = action[1]
            self.excluded.symmetric_difference_update({name})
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
            self.visible = not self.visible
            if self.visible:
                self.root.deiconify()
                self._apply_window_style()
            else:
                self.root.withdraw()
        elif kind == "edit_mode":
            self.edit_mode = not self.edit_mode
            self._apply_window_style()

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
    def candidates(self):
        found = [e for e, s in self.evidence.items() if s == FOUND]
        ruled = [e for e, s in self.evidence.items() if s == RULED_OUT]
        tol = float(self.cfg["speed_tolerance"])
        out = []
        for g in self.ghosts:
            if not evidence_keeps(g, found, ruled, self.n_evi):
                continue
            if self.los_filter is not None and g["name"] != "The Mimic" and g["has_los"] != self.los_filter:
                continue
            sf = self.speed_filter
            if sf in ("Slow", "Normal", "Fast") and sf not in speed_categories(g):
                continue
            if sf == "Tapped" and self.tap_speed is not None and not speed_matches(g, self.tap_speed, tol):
                continue
            out.append(g)
        return out

    # ---------------- rendering ----------------
    def render(self):
        mode = {3: "3 EVIDENCE", 2: "NIGHTMARE (2)", 1: "INSANITY (1)", 0: "APOCALYPSE (0)"}.get(self.n_evi, "")
        edit = "   [EDIT: drag / click]" if self.edit_mode else ""
        cands = self.candidates()
        live = [g for g in cands if g["name"] not in self.excluded]
        self.header.config(text=f"PHASMO  ·  {mode}  ·  {len(live)} left{edit}",
                           fg=GOLD if self.edit_mode else ACCENT)

        for e, lbl in self.ev_labels.items():
            s = self.evidence[e]
            disabled = self.n_evi == 0 and e != "Ghost Orbs"
            if s == FOUND:
                lbl.config(bg="#173b22", fg=GREEN, font=self.f_bold)
            elif s == RULED_OUT:
                lbl.config(bg="#3b1717", fg=RED, font=self.f_strike)
            else:
                lbl.config(bg="#1a1f26", fg=DIM if disabled else FG, font=self.f_norm)

        hk = self.cfg["hotkeys"]
        if self.tap_speed is not None:
            n = len(self.taps)
            self.steps.config(text=f"Steps: {self.tap_speed:.2f} m/s  ·  {self.tap_bpm:.0f} bpm  ·  {n} taps",
                              fg=ACCENT)
        elif self.taps:
            self.steps.config(text=f"Steps: keep tapping {hk['tap'].upper()}…", fg=FG)
        else:
            self.steps.config(text=f"Steps: tap {hk['tap'].upper()} on each footstep", fg=DIM)

        sf = self.speed_filter or "any"
        lf = {None: "any", True: "speeds up", False: "no speed-up"}[self.los_filter]
        self.filters.config(text=f"Speed [{hk['speed_filter'].upper()}]: {sf}    "
                                 f"LOS [{hk['los_filter'].upper()}]: {lf}")

        self._render_ghosts(cands)
        self._render_timers()

        if self.edit_mode:
            self.close_btn.pack(side="right")
        else:
            self.close_btn.pack_forget()

        if self.edit_mode:
            self.help.config(text=(
                f"{hk['smudge_timer'].upper()} smudge timer · {hk['cooldown_timer'].upper()} cooldown · "
                f"{hk['evidence_count'].upper()} evidence count\n"
                f"{hk['reset'].upper()} reset · {hk['toggle_visible'].upper()} hide · "
                f"{hk['edit_mode'].upper()} exit edit · click ghost to cross out"))
            self.help.pack(fill="x")
        else:
            self.help.pack_forget()

    def _render_ghosts(self, cands):
        t = self.text
        t.config(state="normal")
        t.delete("1.0", "end")
        for tag in t.tag_names():
            if tag.startswith("g:"):
                t.tag_delete(tag)

        found = {e for e, s in self.evidence.items() if s == FOUND}
        ruled = {e for e, s in self.evidence.items() if s == RULED_OUT}
        tol = float(self.cfg["speed_tolerance"])
        live = [g for g in cands if g["name"] not in self.excluded]
        crossed = [g for g in cands if g["name"] in self.excluded]

        def ghost_tag(name):
            tag = "g:" + name
            t.tag_bind(tag, "<Button-1>", lambda _e, n=name: self._click(("ghost", n)))
            return tag

        def is_match(g):
            return self.tap_speed is not None and speed_matches(g, self.tap_speed, tol)

        if not live:
            t.insert("end", "No ghost matches. Check your evidence.\n", "warn")
        elif len(live) > int(self.cfg["detail_threshold"]):
            for i, g in enumerate(live):
                tags = ("name", "match", ghost_tag(g["name"])) if is_match(g) else ("name", ghost_tag(g["name"]))
                t.insert("end", g["name"], tags)
                if i < len(live) - 1:
                    t.insert("end", "  ·  ", "dim")
            t.insert("end", "\n")
        else:
            for g in live:
                gt = ghost_tag(g["name"])
                t.insert("end", g["name"], ("name", "match", gt) if is_match(g) else ("name", gt))
                t.insert("end", "  ")
                for e in g["evidence"]:
                    if e in found:
                        tag = "found"
                    elif e in ruled:
                        tag = "ruled"
                    elif self.n_evi < 3 and e == g.get("nightmare_evidence"):
                        tag = "guaranteed"
                    else:
                        tag = "dim"
                    t.insert("end", SHORT[e], tag)
                    t.insert("end", " ")
                hunt = "/".join(g["hunt_sanity"])
                los = "" if g["has_los"] else " · no LOS"
                t.insert("end", f"\n   hunt {hunt} · {g['speed']}{los}\n", "dim")
                if len(live) <= 3:
                    for tell in g["tells"][:4]:
                        t.insert("end", f"• {tell}\n", "small")

        if crossed:
            t.insert("end", "\n")
            for g in crossed:
                t.insert("end", g["name"], ("struck", ghost_tag(g["name"])))
                t.insert("end", "  ")

        t.update_idletasks()
        if t.winfo_width() > 10:
            lines = t.count("1.0", "end-1c", "displaylines")
            lines = (lines[0] if isinstance(lines, tuple) else lines) or 1
        else:  # not laid out yet: estimate, a re-render follows once mapped
            lines = int(t.index("end-1c").split(".")[0])
        t.config(height=max(1, min(lines, 40)), state="disabled")

    def _render_timers(self):
        now = time.perf_counter()
        parts = []
        if self.smudge_start:
            el = now - self.smudge_start
            marks = []
            for label, secs in (("Demon", 60), ("Std", 90), ("Spirit", 180)):
                marks.append(f"{label}{' ✓' if el >= secs else f' {secs - el:.0f}s'}")
            parts.append(f"Smudge {el:4.0f}s  →  " + "  ".join(marks))
            if el > 240:
                self.smudge_start = None
        if self.cooldown_start:
            el = now - self.cooldown_start
            std, demon = max(0, 25 - el), max(0, 20 - el)
            if std <= 0:
                parts.append("Cooldown over: can hunt again")
            else:
                parts.append(f"Hunt cooldown {std:4.1f}s  (Demon {demon:.1f}s)")
            if el > 35:
                self.cooldown_start = None
        if parts:
            self.timers.config(text="\n".join(parts))
            if not self.timers.winfo_ismapped():
                self.timers.pack(fill="x", after=self.filters)
        elif self.timers.winfo_ismapped():
            self.timers.pack_forget()

    def _tick(self):
        if self.smudge_start or self.cooldown_start or self.timers.winfo_ismapped():
            self._render_timers()
        # Footstep tapping goes stale after 5s without a tap.
        if self.taps and time.perf_counter() - self.taps[-1] > 5.0 and self.tap_speed is None:
            self.taps = []
            self.render()
        self.root.after(250, self._tick)

    def run(self):
        print("Phasmo Overlay running. Close this window or press Ctrl+C to quit.")
        try:
            self.root.mainloop()
        finally:
            keyboard.unhook_all()


if __name__ == "__main__":
    Overlay().run()

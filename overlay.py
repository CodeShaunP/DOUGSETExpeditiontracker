"""PoE2 rune overlay: python overlay.py [--image screenshot.png]"""
import argparse
import base64
import os
import sys
import threading
import time
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import simpledialog, ttk

import cv2
import numpy as np

from banner import RED, WHITE, Banner
from explosives import SlotWatch
from labels import AWAY, Labels, currency_picture
from marks import Marks, MapWatch, Path as BlastPath
from party import Party, read_code
from pictures import read_picture
from prices import Prices
from rumours import COLORS, TABLE, Ranks, RumourWatch
from runelist import GROUPS, NAMES, PURPLE
from screen import screenshots
from tracker import NAMED, Tracker, closest
from traverse import around, on_button
from updates import INSTALLED, VERSION, Updates

GAME_TITLE = "Path of Exile 2"
ICON = Path(__file__).parent / "packaging" / "icon.ico"
SCAN_SECONDS = 0.2
NOTICE_SECONDS = 15     # how long the status line says what a click on Traverse did
WARNING_SECONDS = 8
UNMARKED_SECONDS = 2    # before the status line says why there are no marks
BG, PANEL, FG, DIM, GOLD = "#17130f", "#241d16", "#e8dcc4", "#95876f", "#d9a441"
VIOLET, LINE = "#c79bff", "#4a3d2c"


CTRL, SHIFT, ALT, ESCAPE = 0x11, 0x10, 0x12, 0x1B
HOLD = {CTRL: "Ctrl", SHIFT: "Shift", ALT: "Alt"}
# Not for a shortcut: left and right click, the keys held with another one, and codes that aren't a key.
NO_SHORTCUT = {1, 2, 3, *HOLD, *range(0xA0, 0xA6), 0x5B, 0x5C, 0xE5, 0xE7, 0xFF}
KEY_NAMES = {4: "Middle mouse", 5: "Mouse 4", 6: "Mouse 5", 0x13: "Pause", 0x21: "Page Up", 0x22: "Page Down",
             0x23: "End", 0x24: "Home", 0x25: "Left", 0x26: "Up", 0x27: "Right", 0x28: "Down", 0x2C: "Print Screen",
             0x2D: "Insert", 0x2E: "Delete", 0x6F: "Num /", 0x90: "Num Lock"}


class Game:
    """The game window, read through ordinary Windows calls. Never sends it input."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.c, self.w = ctypes, wintypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()
        if not INSTALLED:       # or the taskbar shows Python's icon
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CodeShaunP.ExpeditionTracker")
        self.u = ctypes.WinDLL("user32")
        self.u.GetForegroundWindow.restype = wintypes.HWND
        self.u.WindowFromPoint.argtypes = [wintypes.POINT]
        self.u.WindowFromPoint.restype = wintypes.HWND
        self.u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        self.u.GetAncestor.restype = wintypes.HWND
        self.u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self.u.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        self.u.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
        self.u.GetAsyncKeyState.restype = ctypes.c_short
        self.down = False

    def _is_game(self, hwnd):
        text = self.c.create_unicode_buffer(256)
        self.u.GetWindowTextW(hwnd, text, 256)
        return text.value.strip() == GAME_TITLE

    def area(self):
        """Screen rectangle of the game while it is in front, else None."""
        hwnd = self.u.GetForegroundWindow()
        if not hwnd or not self._is_game(hwnd):
            return None
        rect, origin = self.w.RECT(), self.w.POINT(0, 0)
        self.u.GetClientRect(hwnd, self.c.byref(rect))
        self.u.ClientToScreen(hwnd, self.c.byref(origin))
        if rect.right < 300 or rect.bottom < 300:
            return None
        return {"left": origin.x, "top": origin.y, "width": rect.right, "height": rect.bottom}

    def clicked(self):
        """Screen position of a new left click on the game, else None."""
        state = self.u.GetAsyncKeyState(0x01)
        down = bool(state & 0x8000)
        # The low bit catches a click shorter than the time between two calls.
        new, self.down = bool(state & 1) or (down and not self.down), down
        if not new:
            return None
        p = self.w.POINT()
        self.u.GetCursorPos(self.c.byref(p))
        hwnd = self.u.WindowFromPoint(p)
        if not hwnd or not self._is_game(self.u.GetAncestor(hwnd, 2)):
            return None        # on the overlay or another window
        return p.x, p.y

    def is_down(self, key):
        """Is this key or mouse button, a Windows key code, held down?"""
        return bool(self.u.GetAsyncKeyState(key) & 0x8000)

    def key_name(self, key):
        if key in KEY_NAMES:
            return KEY_NAMES[key]
        text = self.c.create_unicode_buffer(64)
        self.u.GetKeyNameTextW(self.u.MapVirtualKeyW(key, 0) << 16, text, 64)
        return text.value or f"Key {key}"

    def on_a_screen(self, x, y):
        self.u.MonitorFromPoint.argtypes = [self.w.POINT, self.w.DWORD]
        self.u.MonitorFromPoint.restype = self.w.HMONITOR
        return bool(self.u.MonitorFromPoint(self.w.POINT(x, y), 0))

    def keep_focus(self, tk_window, click_through=False):
        """The window never takes focus from the game. With `click_through`, clicks go to the game too."""
        hwnd = self.u.GetAncestor(self.w.HWND(tk_window.winfo_id()), 2)
        get, put = self.u.GetWindowLongPtrW, self.u.SetWindowLongPtrW
        get.argtypes, get.restype = [self.w.HWND, self.c.c_int], self.c.c_ssize_t
        put.argtypes, put.restype = [self.w.HWND, self.c.c_int, self.c.c_ssize_t], self.c.c_ssize_t
        style = 0x08000000 | 0x80                       # NOACTIVATE, TOOLWINDOW
        if click_through:
            style |= 0x80000 | 0x20                     # LAYERED, TRANSPARENT
        put(hwnd, -20, get(hwnd, -20) | style)


class Shortcut:
    """One key that works while the game is in front. It is only listened to: the game gets it as well."""

    def __init__(self, game, saved):
        self.game = game
        self.keys = saved or []         # Windows key codes: the ones to hold, then the key itself
        self.held = True                # still down since it was last used or chosen
        self.before = None              # while choosing: the keys that were down already

    @property
    def name(self):
        return " + ".join(HOLD.get(k) or self.game.key_name(k) for k in self.keys)

    def pressed(self):
        """Was it pressed since the last call?"""
        if not self.keys or self.before is not None:
            return False
        held, self.held = self.held, self.game.is_down(self.keys[-1])
        return self.held and not held and all(map(self.game.is_down, self.keys[:-1]))

    def choose(self):
        """The next key pressed becomes the shortcut."""
        self.before = self._down()

    def chosen(self):
        """To call again and again while choosing. True once that is over."""
        down = self._down()
        new = down - self.before
        self.before &= down
        if not new:
            return False
        key = min(new)
        if key != ESCAPE:
            self.keys = [k for k in HOLD if self.game.is_down(k)] + [key]
        self.before, self.held = None, True
        return True

    def _down(self):
        return {k for k in range(1, 255) if k not in NO_SHORTCUT and self.game.is_down(k)}


class Overlay:
    def __init__(self, tracker, game=None, relay=None):
        self.tracker, self.game = tracker, game
        self.party = Party(tracker, relay)
        self.prices = Prices(tracker.folder, self.party.relay)
        self.updates = Updates(tracker.folder)
        self.settings = self.party_window = self.reasons = self._shown = None
        self.area = None
        self.frame = None           # the last screenshot of the game, from the scan loop
        self.screen = None          # for screenshots from the window's own thread
        self.notice = None          # (text, when) for the status line
        warn = self.prices.settings["warn"]
        if isinstance(warn, list):
            tracker.warn = {n for n in warn if isinstance(n, str)} & NAMES
        self.unmarked = None, 0.0   # why no marks show, and since when
        self.warned = None, 0       # the last warning, and when that was
        self.error = self.loot_error = None
        self.root = root = tk.Tk()
        try:
            root.iconbitmap(default=str(ICON))
        except tk.TclError:
            pass                # only Windows can read it
        root.title("Carried runes")
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.attributes("-alpha", 0.92)
        root.configure(bg=GOLD)
        root.geometry("+{}+{}".format(*self._last_place()))
        frame = tk.Frame(root, bg=BG)
        frame.pack(padx=1, pady=1)
        head = tk.Frame(frame, bg=PANEL)
        head.pack(fill="x")
        title = tk.Label(head, text="Carried runes", bg=PANEL, fg=GOLD, font=("Segoe UI", 11, "bold"))
        title.pack(side="left", padx=8, pady=5)
        self._button(head, "✕", root.destroy).pack(side="right", padx=6)
        self._button(head, "—", self._minimize).pack(side="right", padx=6)
        self._button(head, "New expedition", self._new_expedition).pack(side="right", padx=6)
        self._button(head, "Settings", self._open_settings, opens=True).pack(side="right", padx=6)
        if self.party.relay:
            self._button(head, "Party", self._open_party, opens=True).pack(side="right", padx=6)
        for w in (head, title):
            w.bind("<Button-1>", self._grab)
            w.bind("<B1-Motion>", self._drag)
            w.bind("<ButtonRelease-1>", lambda e: self._keep_place())
        self.toggle = self._button(head, "Hide table", self._toggle_table)
        self.toggle.pack(side="right", padx=6)
        self.marks_button = self._button(head, "", self._toggle_marks)
        self.marks_button.pack(side="right", padx=6)
        self.on_map = tk.BooleanVar(root, self.prices.settings["on_map"])
        self._name_marks_button()
        self.news = tk.Frame(frame, bg=BG)      # only there while a new version is ready
        self.news.pack(fill="x")
        self.news_shown = None
        middle = tk.Frame(frame, bg=BG)
        middle.pack(fill="both", padx=8, pady=6)
        self.body = tk.Frame(middle, bg=BG)
        self.body.pack(side="left", anchor="n")
        self.table = tk.Frame(middle, bg=BG)
        self.table.pack(side="right", anchor="n", padx=(16, 0))
        if not self.prices.settings["table"]:
            self._toggle_table()
        self.total = tk.Frame(frame, bg=PANEL)
        self.total.pack(fill="x")
        foot = tk.Frame(frame, bg=BG)
        foot.pack(fill="x", padx=8, pady=6)
        self._button(foot, "Rumour ranks", self._toggle_reasons, opens=True).pack(side="right", anchor="s", padx=(12, 0))
        self.status = tk.Label(foot, bg=BG, fg=DIM, font=("Segoe UI", 9), anchor="w",
                               justify="left", wraplength=300)
        self.status.pack(side="left", fill="x")
        self._make_taskbar_button()
        root.update_idletasks()
        if game:
            game.keep_focus(root)
            self.labels = Labels(root, self.prices.icon)
            game.keep_focus(self.labels.window, click_through=True)
            self.marks = Marks(root, lambda window: game.keep_focus(window, click_through=True), GOLD)
            self.blast_path = BlastPath(root, lambda window: game.keep_focus(window, click_through=True))
            self.shortcut = Shortcut(game, self.prices.settings["marks_key"])
            self.map = MapWatch(tracker, game, lambda: self.prices.settings["on_map"])
            threading.Thread(target=self.map.loop, daemon=True).start()
            # In someone else's party only the host's explosives count.
            self.slot = SlotWatch(tracker, game, self.map.follower,
                                  lambda: self.prices.settings["on_map"] and tracker.party_blasts is None)
            threading.Thread(target=self.slot.loop, daemon=True).start()
            self.banner = Banner(root)
            game.keep_focus(self.banner.window, click_through=True)
            self.ranks = Ranks(root)
            game.keep_focus(self.ranks.window, click_through=True)
            # The box and a Remnant's panel are never open together.
            self.rumours = RumourWatch(lambda: self.frame,
                                       lambda: self.prices.settings["rumours"] and not tracker.rows)
            threading.Thread(target=self.rumours.loop, daemon=True).start()
            threading.Thread(target=self._scan_loop, daemon=True).start()
        threading.Thread(target=self._loot_loop, daemon=True).start()
        threading.Thread(target=self._price_loop, daemon=True).start()
        self.party.begin()
        if INSTALLED:
            threading.Thread(target=self.updates.loop, daemon=True).start()
        self._tick()

    @staticmethod
    def _button(parent, text, command, opens=False):
        """With `opens`, for a command that opens a window, it waits until the mouse button is up again.

        Otherwise the button is still held on this window while the new one appears, which can cost it a click.
        """
        b = tk.Label(parent, text=text, bg=parent["bg"], fg=DIM, font=("Segoe UI", 9), cursor="hand2")
        if opens:
            b.bind("<ButtonRelease-1>", lambda e: 0 <= e.x < b.winfo_width() and 0 <= e.y < b.winfo_height()
                   and command())
        else:
            b.bind("<Button-1>", lambda e: command())
        b.bind("<Enter>", lambda e: b.config(fg=FG))
        b.bind("<Leave>", lambda e: b.config(fg=DIM))
        return b

    def _form(self, title):
        """A window to click and type in. It gets the focus, or the first click would only do that."""
        window = tk.Toplevel(self.root, bg=BG, padx=12, pady=10)
        window.title(title)
        window.transient(self.root)         # always above the tracker's own window
        window.attributes("-topmost", True)
        window.resizable(False, False)
        window.geometry(f"+{self.root.winfo_x() + 40}+{self.root.winfo_y() + 40}")
        window.after_idle(window.focus_force)
        return window

    def _grab(self, e):
        window = e.widget.winfo_toplevel()
        self.grip = e.x_root - window.winfo_x(), e.y_root - window.winfo_y()

    def _drag(self, e):
        e.widget.winfo_toplevel().geometry(f"+{e.x_root - self.grip[0]}+{e.y_root - self.grip[1]}")

    def _last_place(self):
        """Where the window was left, unless that isn't on a screen any more."""
        place = self.prices.settings["place"]
        if isinstance(place, list) and len(place) == 2 and all(type(n) is int for n in place):
            x, y = place[0] + 60, place[1] + 12         # on the title, to drag it by
            root = self.root
            left, top = root.winfo_vrootx(), root.winfo_vrooty()
            if self.game.on_a_screen(x, y) if self.game else (
                    left <= x < left + root.winfo_vrootwidth() and top <= y < top + root.winfo_vrootheight()):
                return place
        return 40, 120

    def _keep_place(self):
        place = [self.root.winfo_x(), self.root.winfo_y()]
        if self.minimized is None and place != self.prices.settings["place"]:
            self.prices.set("place", place)

    def _make_taskbar_button(self):
        """An invisible window that is only there, minimized, while the tracker is: its taskbar button.

        The tracker's own window can't have one, as it is kept off the taskbar and Alt+Tab, away from the game's focus.
        """
        self.minimized = None       # while minimized: [(window, its place)], a place of None for a withdrawn one
        self.taskbar = window = tk.Toplevel(self.root)
        window.withdraw()
        window.title("Expedition Tracker")
        window.attributes("-alpha", 0)
        window.protocol("WM_DELETE_WINDOW", self.root.destroy)      # "Close window" on the taskbar
        window.bind("<Map>", self._restore)                         # a click on the taskbar

    def _minimize(self):
        """Puts the tracker's windows away until its taskbar button is clicked. What is drawn on the game stays."""
        if self.minimized is not None:
            return
        self.minimized = []
        for window in (self.root, self.reasons, self.settings, self.party_window):
            if not window or not window.winfo_exists():
                continue
            if window.overrideredirect():       # moved away, as showing it again could take focus from the game
                self.minimized.append((window, f"+{window.winfo_x()}+{window.winfo_y()}"))
                window.geometry(AWAY)
            elif window.state() == "normal":
                self.minimized.append((window, None))
                window.withdraw()
        self.taskbar.iconify()

    def _restore(self, _=None):
        if self.minimized is None:
            return
        windows, self.minimized = self.minimized, None
        self.taskbar.withdraw()
        for window, place in windows:
            if place:
                window.geometry(place)
            else:
                window.deiconify()

    def _toggle_reasons(self):
        """Opens or closes the table that tells why each island rumour has its rank."""
        if self.reasons and self.reasons.winfo_exists():
            self.reasons.destroy()
            return
        # Without a title bar, like the tracker's own window: it must not take focus from the game, as the
        # ranks beside the rumours are only there while the game is in front.
        self.reasons = window = tk.Toplevel(self.root, bg=GOLD)
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        window.geometry(AWAY)
        frame = tk.Frame(window, bg=BG)
        frame.pack(padx=1, pady=1)
        head = tk.Frame(frame, bg=PANEL)
        head.pack(fill="x")
        title = tk.Label(head, text="Island rumours", bg=PANEL, fg=GOLD, font=("Segoe UI", 11, "bold"))
        title.pack(side="left", padx=8, pady=5)
        self._button(head, "✕", window.destroy).pack(side="right", padx=6)
        for w in (head, title):
            w.bind("<Button-1>", self._grab)
            w.bind("<B1-Motion>", self._drag)
        table = tk.Frame(frame, bg=BG)
        table.pack(padx=8, pady=6)
        for column, text in enumerate(("Rank", "Rumour", "Zone", "Why it is rated here")):
            tk.Label(table, text=text, bg=BG, fg=DIM, font=("Segoe UI", 9)
                     ).grid(row=0, column=column, sticky="w", padx=6)
        for n, line in enumerate(TABLE):
            rank, rumour, zone, why = line
            tk.Frame(table, bg=LINE, height=1).grid(row=2 * n + 1, column=0, columnspan=4, sticky="ew")
            for column, (text, color, bold) in enumerate((
                    (rank, COLORS[rank], "bold"), (rumour, FG, "bold"), (zone, FG, "normal"), (why, FG, "normal"))):
                tk.Label(table, text=text, bg=BG, fg=color, font=("Segoe UI", 9, bold), justify="left",
                         wraplength=460 if column == 3 else 0
                         ).grid(row=2 * n + 2, column=column, sticky="nw", padx=6, pady=1)
        window.update_idletasks()
        if self.game:
            self.game.keep_focus(window)
        # Beside the tracker, on the side with more room if it doesn't fit on the right. All monitors together are one big "vroot".
        root, width, height = self.root, window.winfo_reqwidth(), window.winfo_reqheight()
        left, top = root.winfo_vrootx(), root.winfo_vrooty()
        right, bottom = left + root.winfo_vrootwidth(), top + root.winfo_vrootheight()
        x = root.winfo_x() + root.winfo_width() + 8
        if x + width > right and root.winfo_x() - left > right - x:
            x = root.winfo_x() - width - 8
        x = max(left, min(x, right - width))
        y = max(top, min(root.winfo_y(), bottom - height))
        window.geometry(f"+{x}+{y}")

    def _toggle_table(self):
        if self.table.winfo_manager():
            self.table.pack_forget()
        else:
            self.table.pack(side="right", anchor="n", padx=(16, 0))
        shown = bool(self.table.winfo_manager())
        self.toggle.config(text="Hide table" if shown else "Show table")
        if shown != self.prices.settings["table"]:
            self.prices.set("table", shown)

    def _marks_shown(self):
        return self.prices.settings["on_map"] and self.prices.settings["marks_shown"]

    def _toggle_marks(self):
        """Hides the marks on the game's map or shows them. Hidden ones keep their places."""
        show = not self._marks_shown()
        self.prices.set("marks_shown", show)
        if show and not self.on_map.get():
            self.on_map.set(True)
            self.prices.set("on_map", True)
        self._name_marks_button()

    def _name_marks_button(self):
        self.marks_button.config(text="Hide marks" if self._marks_shown() else "Show marks")

    def _scan_loop(self):
        with screenshots() as screen:
            while True:
                start = time.monotonic()
                try:
                    area = self.game.area()
                    if area:
                        shot = np.ascontiguousarray(np.asarray(screen.grab(area))[:, :, :3])
                        self.frame = shot
                        self.tracker.scan(shot)
                    else:
                        self.frame = None
                    self.area, self.error = area, None
                except Exception as e:      # keep scanning, but show it
                    traceback.print_exc()
                    self.error = f"Scan failed: {e}"
                time.sleep(max(0.05, SCAN_SECONDS - (time.monotonic() - start)))

    def _loot_loop(self):
        while True:
            try:
                self.tracker.read_loot()
            except Exception as e:      # the runes still work without it
                traceback.print_exc()
                self.loot_error = f"Can't read loot names: {e}"
                return
            time.sleep(0.2)

    def _price_loop(self):
        while True:
            try:
                # Nothing is fetched while there is no loot to price.
                if (self.tracker.choices or self.tracker.rows) and self.prices.refresh():
                    self.tracker.changed = True
                if self.prices.get_icons():         # the map total shows them without loot too
                    self.tracker.changed = True
            except Exception as e:
                traceback.print_exc()
                self.prices.error = f"Can't update prices: {e}"
                time.sleep(60)
            time.sleep(0.5)

    def _open_settings(self):
        if self.settings and self.settings.winfo_exists():
            self.settings.lift()
            self.settings.focus_force()
            return
        self.settings = window = self._form("Settings")
        tk.Label(window, text="League for prices", bg=BG, fg=FG, font=("Segoe UI", 10)).pack(anchor="w")
        league = ttk.Combobox(window, state="readonly", width=34, font=("Segoe UI", 10))
        # The list is as new as the last prices, so read it each time it opens.
        league.config(postcommand=lambda: league.config(values=self._leagues()))
        league.set(self.prices.league)
        league.pack(anchor="w", pady=(2, 8))
        when = tk.Label(window, bg=BG, fg=DIM, font=("Segoe UI", 9), justify="left", wraplength=280)
        when.pack(anchor="w")

        def choose(_):
            self.prices.choose(league.get())
            self.tracker.changed = True

        row = tk.Frame(window, bg=BG)
        row.pack(anchor="w", pady=(8, 0))
        tk.Label(row, text="Prices below 1 divine in", bg=BG, fg=FG, font=("Segoe UI", 10)).pack(side="left")
        small = tk.StringVar(window, self.prices.small)

        def choose_small():
            self.prices.set("small", small.get())
            self.tracker.changed = True

        for unit, text in (("ex", "Exalted"), ("chaos", "Chaos")):
            tk.Radiobutton(row, text=text, value=unit, variable=small, command=choose_small, bg=BG, fg=FG,
                           activebackground=BG, activeforeground=FG, selectcolor=PANEL, font=("Segoe UI", 10)
                           ).pack(side="left", padx=(6, 0))

        on_screen = tk.BooleanVar(window, self.prices.settings["on_screen"])
        tk.Checkbutton(window, text="Show prices on the game screen", variable=on_screen, bg=BG, fg=FG,
                       activebackground=BG, activeforeground=FG, selectcolor=PANEL, font=("Segoe UI", 10),
                       command=lambda: self.prices.set("on_screen", on_screen.get())
                       ).pack(anchor="w", pady=(8, 0))

        def use_marks():
            self.prices.set("on_map", self.on_map.get())
            self.prices.set("marks_shown", True)
            self._name_marks_button()

        tk.Checkbutton(window, text="Mark picked Remnants on the game's map", variable=self.on_map, bg=BG, fg=FG,
                       activebackground=BG, activeforeground=FG, selectcolor=PANEL, font=("Segoe UI", 10),
                       command=use_marks).pack(anchor="w")
        row = tk.Frame(window, bg=BG)
        row.pack(anchor="w", pady=(4, 0))
        tk.Label(row, text="Order of explosives on it:", bg=BG, fg=FG, font=("Segoe UI", 10)).pack(side="left")
        blasts = tk.StringVar(window, self.prices.settings["blasts"])
        for value, text in (("fired", "After detonating"), ("always", "Always"), ("never", "Never")):
            tk.Radiobutton(row, text=text, value=value, variable=blasts, bg=BG, fg=FG, activebackground=BG,
                           activeforeground=FG, selectcolor=PANEL, font=("Segoe UI", 10),
                           command=lambda: self.prices.set("blasts", blasts.get())).pack(side="left", padx=(6, 0))
        if self.game:
            self._shortcut_settings(window)
        rumours = tk.BooleanVar(window, self.prices.settings["rumours"])
        tk.Checkbutton(window, text="Show ranks beside island rumours", variable=rumours, bg=BG, fg=FG,
                       activebackground=BG, activeforeground=FG, selectcolor=PANEL, font=("Segoe UI", 10),
                       command=lambda: self.prices.set("rumours", rumours.get())).pack(anchor="w", pady=(4, 0))

        self._warning_settings(window)

        tk.Label(window, text=f"Version {VERSION}", bg=BG, fg=FG, font=("Segoe UI", 10)
                 ).pack(anchor="w", pady=(12, 0))
        news = tk.Label(window, bg=BG, fg=DIM, font=("Segoe UI", 9), justify="left", wraplength=280)
        news.pack(anchor="w")
        if INSTALLED:
            button = tk.Button(window, bg=PANEL, fg=FG, activebackground=LINE, activeforeground=FG, relief="flat",
                               font=("Segoe UI", 10), padx=8,
                               command=lambda: self._update() if self.updates.ready else self._check_updates())
            button.pack(anchor="w", pady=(4, 0))
        else:
            news.config(text="Started with run.bat, so update it with git.")

        def show_news():
            if INSTALLED:
                news.config(text=self.updates.text)
                button.config(text="Update now" if self.updates.ready else "Check for updates",
                              state="disabled" if self.updates.busy else "normal")
                news.after(200, show_news)

        show_news()

        def show_age():
            updated = self.prices.updated()
            when.config(text=self.prices.error or (
                f"Prices from poe.ninja, {max(0, int((time.time() - updated) / 60))} min old" if updated
                else "Prices come from poe.ninja. They are loaded once a Remnant is open or loot is listed."))
            when.after(1000, show_age)

        league.bind("<<ComboboxSelected>>", choose)
        show_age()

    def _warning_settings(self, window):
        """Which runes give a warning when a combination with them is picked."""
        tracker = self.tracker
        row = tk.Frame(window, bg=BG)
        row.pack(anchor="w", pady=(12, 0))
        tk.Label(row, text="Warn when picking a combination with:", bg=BG, fg=FG, font=("Segoe UI", 10)
                 ).pack(side="left")
        change = self._button(row, "", lambda: toggle())
        change.config(bg=PANEL, fg=GOLD, padx=8, pady=2, font=("Segoe UI", 10, "bold"))
        change.bind("<Leave>", lambda e: change.config(fg=GOLD))
        change.pack(side="left", padx=6)
        chosen = tk.Label(window, bg=BG, fg=FG, font=("Segoe UI", 10, "bold"), justify="left", wraplength=320)
        chosen.pack(anchor="w")
        party = tk.Label(window, bg=BG, fg=DIM, font=("Segoe UI", 9), justify="left", wraplength=320)
        party.pack(anchor="w")
        grid = tk.Frame(window, bg=BG)
        ticks = {}
        for n, name in enumerate(name for group in GROUPS for name in group):
            ticks[name] = tk.BooleanVar(window, name in tracker.warn)
            tk.Checkbutton(grid, text=name, variable=ticks[name], command=lambda: choose(), bg=BG,
                           fg=VIOLET if name in PURPLE else FG, activebackground=BG, activeforeground=FG,
                           selectcolor=PANEL, font=("Segoe UI", 9), pady=0
                           ).grid(row=n % 11, column=n // 11, sticky="w")

        def toggle():
            if grid.winfo_manager():
                grid.pack_forget()
            else:
                grid.pack(anchor="w", after=party)
            show()

        def choose():
            tracker.warn = {name for name, tick in ticks.items() if tick.get()}
            self.prices.set("warn", sorted(tracker.warn))
            tracker.changed = True          # the marks in the list
            show()

        def show():
            change.config(text="Done" if grid.winfo_manager() else "Change")
            chosen.config(text=", ".join(sorted(tracker.warn)) or "None")

        def show_party():
            theirs = ", ".join(sorted(tracker.party_warn))
            party.config(text="Everyone in your party is warned about these too." if self.party.host else
                         f"The party's host also warns about: {theirs}" if theirs else "")
            party.after(200, show_party)

        show()
        show_party()

    def _shortcut_settings(self, window):
        """The key that hides and shows the marks."""
        shortcut = self.shortcut
        row = tk.Frame(window, bg=BG)
        row.pack(anchor="w", pady=(4, 0))
        tk.Label(row, text="Key to hide or show the marks:", bg=BG, fg=FG, font=("Segoe UI", 10)).pack(side="left")
        key = self._button(row, "", lambda: start())
        key.config(bg=PANEL, fg=GOLD, padx=8, pady=2, font=("Segoe UI", 10, "bold"))
        key.bind("<Leave>", lambda e: key.config(fg=GOLD))
        key.pack(side="left", padx=6)
        clear = self._button(row, "✕", lambda: save([]))
        clear.pack(side="left")
        tk.Label(window, text="It works while the game is in front, and the game gets it too. Choose one that does "
                              "nothing there and that you don't type in chat.",
                 bg=BG, fg=DIM, font=("Segoe UI", 9), justify="left", wraplength=280).pack(anchor="w")

        def save(keys):
            shortcut.keys, shortcut.before = keys, None
            self.prices.set("marks_key", keys)
            key.config(text=shortcut.name or "None")

        def start():
            if shortcut.before is None:
                window.focus_set()          # so that the key doesn't change the league
                shortcut.choose()
                key.config(text="Press a key, Esc to cancel")
                wait()

        def wait():
            if shortcut.before is None:     # cleared meanwhile
                return
            if shortcut.chosen():
                save(shortcut.keys)
            else:
                key.after(15, wait)

        def closed(event):
            if event.widget is window:
                shortcut.before = None

        window.bind("<Destroy>", closed, add="+")
        save(shortcut.keys)

    def _new_expedition(self, start="S"):
        """Empties the list. In a party only the host can, or every member's new map would do it for all."""
        if self.party.can_clear:
            self.tracker.reset()
            self.notice = f"{start}tarted a new expedition", time.monotonic()
        else:
            self.notice = "Only the party's host can start a new expedition", time.monotonic()

    def _open_party(self):
        if self.party_window and self.party_window.winfo_exists():
            self.party_window.lift()
            self.party_window.focus_force()
            return
        party = self.party
        self.party_window = window = self._form("Party")

        def text(parent, words, color=FG, size=10, **more):
            return tk.Label(parent, text=words, bg=BG, fg=color, font=("Segoe UI", size), justify="left",
                            wraplength=300, **more)

        def button(parent, words, command):
            b = self._button(parent, words, command)
            b.config(bg=PANEL, fg=GOLD, padx=10, pady=4, font=("Segoe UI", 10, "bold"))
            b.bind("<Leave>", lambda e: b.config(fg=GOLD))
            return b

        outside, inside = tk.Frame(window, bg=BG), tk.Frame(window, bg=BG)
        text(outside, "Create a party if you are the one who opens the maps: your Traverse click clears the list "
                      "for everyone.").pack(anchor="w")
        button(outside, "Create party", party.start).pack(anchor="w", pady=(6, 12))
        text(outside, "Or type the code you got. Your own list comes back when you leave.").pack(anchor="w")
        row = tk.Frame(outside, bg=BG)
        row.pack(anchor="w", pady=(6, 0))
        entry = tk.Entry(row, width=12, bg=PANEL, fg=FG, insertbackground=FG, font=("Consolas", 14))
        entry.pack(side="left", padx=(0, 8))

        def join(_=None):
            code = read_code(entry.get())
            if code:
                party.join(code)
            else:
                party.message = "A party code has 8 letters and digits, without I, O, 0 and 1"

        entry.bind("<Return>", join)
        button(row, "Join", join).pack(side="left")

        code = tk.Label(inside, bg=BG, fg=GOLD, font=("Consolas", 24, "bold"))
        code.pack(anchor="w")
        row = tk.Frame(inside, bg=BG)
        row.pack(anchor="w", pady=(6, 0))

        def copy():
            self.root.clipboard_clear()
            self.root.clipboard_append(party.code or "")

        button(row, "Copy code", copy).pack(side="left", padx=(0, 8))
        button(row, "Leave party", party.leave).pack(side="left")
        state = text(window, "", DIM, 9)
        state.pack(side="bottom", anchor="w", pady=(8, 0))

        def close():
            if not party.code:
                party.message = None        # it was about this window
            window.destroy()

        window.protocol("WM_DELETE_WINDOW", close)

        def refresh():
            show, hide = (inside, outside) if party.code else (outside, inside)
            if not show.winfo_manager():
                hide.pack_forget()
                show.pack(anchor="w")
            code.config(text=party.code or "")
            state.config(text=party.status() or "")
            window.after(200, refresh)

        refresh()

    def _check_updates(self):
        threading.Thread(target=self.updates.check, daemon=True).start()

    def _update(self):
        threading.Thread(target=self.updates.install, daemon=True).start()

    def _show_news(self):
        """The line that offers a new version. Nothing is installed until it is clicked."""
        ready, busy = self.updates.ready, self.updates.busy
        news = ready and (self.updates.text, busy)
        if news == self.news_shown:
            return
        self.news_shown = news
        for w in self.news.winfo_children():
            w.destroy()
        if not news:
            self.news.config(height=1)      # an emptied frame keeps its old height otherwise
            return
        tk.Label(self.news, text=news[0], bg=BG, fg=GOLD, font=("Segoe UI", 10, "bold")
                 ).pack(side="left", padx=8, pady=(6, 0))
        if not busy:
            button = self._button(self.news, "Update now", self._update)
            button.config(font=("Segoe UI", 10, "underline"))
            button.pack(side="left", pady=(6, 0))

    def _leagues(self):
        leagues, chosen = self.prices.leagues, self.prices.league
        return leagues if chosen in leagues else [chosen, *leagues]

    def _tick(self):
        if self.updates.closing:
            self.root.destroy()
            return
        self._show_news()
        if self.game:
            at, area = self.game.clicked(), self.area
            if at and area:
                x, y = at[0] - area["left"], at[1] - area["top"]
                now = time.monotonic()
                choice = self.tracker.click(x, y, now, self.map.follower.elsewhere(now))
                if choice:
                    self.map.picked.append(choice["id"])
                    self._warn(self.tracker.unwanted(choice), "in your choice")
                elif self._traverses(x, y, area):
                    self._new_expedition("New map: s")
                elif self.slot.seen:
                    self.slot.clicked(x, y, area["width"], area["height"], now)
            if self.shortcut.pressed() and self.game.area():
                self._toggle_marks()
            self._show_labels(area)
            while self.tracker.arrived:
                self._warn(self.tracker.arrived.pop(0), "picked in your party")
            self._show_warning(area)
            self._show_marks(area)
            self.ranks.show(self.rumours.found, area, self.rumours.rumours.size)
        if self.tracker.changed:
            self.tracker.changed = False
            self._draw()
        text = self.error or ("Test image" if not self.game else
                              self.notice[0] if self.notice and time.monotonic() - self.notice[1] < NOTICE_SECONDS else
                              "Waiting for Path of Exile 2 to be in front" if not self.area else
                              f"Reading {len(self.tracker.rows)} combination(s): click one" if self.tracker.rows
                              else "Open a Remnant's Runeshape Combinations")
        text = "\n".join(filter(None, (text, self.party.status(), self.loot_error, self.prices.error,
                                       *((self._explosives_text(), self.map.error or self._marks_text(), self.slot.error, self.rumours.error) if self.game else ()))))
        if self.status["text"] != text:
            self.status.config(text=text)
        self.root.after(15, self._tick)

    def _explosives_text(self):
        blasts, fired = self.tracker.explosives()
        if blasts:
            lost = f", {blasts.count(None)} without a place on the map" if None in blasts else ""
            return f"{len(blasts)} explosive{'s' if len(blasts) > 1 else ''} {'detonated' if fired else 'placed'}{lost}"

    def _marks_text(self):
        """Why nothing is marked on the game's map, once that has been so for a moment."""
        why, map_ = None, self.map
        blasts, _ = self.tracker.explosives()
        if self.area and (self.tracker.choices or blasts) and self.prices.settings["on_map"] and not map_.paused:
            if not self._marks_shown():
                why = "The marks on the map are hidden: click Show marks"
            elif self.tracker.rows or map_.places or any(map_.path):
                pass
            elif map_.follower.area:
                why = "Nothing picked or placed here has a known place on the map"
            else:
                why = "Map not found yet, so no marks: open the see-through map and walk around a little"
        now = time.monotonic()
        if why != self.unmarked[0]:
            self.unmarked = why, now
        return why if now - self.unmarked[1] > UNMARKED_SECONDS else None

    def _traverses(self, x, y, area):
        """Was this click, at game pixel x, y, on the Traverse button?"""
        left, top, right, bottom = around(x, y, area["width"], area["height"])
        try:
            now = self._grab_screen({"left": area["left"] + left, "top": area["top"] + top,
                                     "width": right - left, "height": bottom - top})
            frame = self.frame
            # The button can look different while it is pressed, so also look at it just before the click.
            before = frame[top:bottom, left:right] if frame is not None else now[:0]
            return any(on_button(p, x - left, y - top, area["height"]) for p in (now, before))
        except Exception:           # a missed click must not stop the window
            traceback.print_exc()
            return False

    def _grab_screen(self, area):
        if self.screen is None:
            self.screen = screenshots()
        return np.ascontiguousarray(np.asarray(self.screen.grab(area))[:, :, :3])

    def _show_labels(self, area):
        """Prices on the game itself, while the panel is open and the game is in front."""
        with self.tracker.lock:
            rows, scale = self.tracker.rows, self.tracker.detector.scale
            found = [(r.x, r.reward_middle, r.loot) for r in rows if r.loot]
        if not area or not self.prices.settings["on_screen"]:
            found = []
        key = (found, scale, area, self.prices.league, self.prices.small, self.prices.updated())
        if key != self._shown:          # drawing costs time, and this runs all the time
            self._shown = key
            priced = [(x, y, self.prices.worth(loot)) for x, y, loot in found]
            self.labels.show([p for p in priced if p[2]], area, scale)

    def _warn(self, runes, where):
        """Starts a warning. A choice made here without such a rune only ends the one about the choice before it."""
        if runes:
            text = f"⚠ {' and '.join(runes)} rune{'s' if len(runes) > 1 else ''} {where}!"
            self.warned = text, time.monotonic()
        elif (self.warned[0] or "").endswith(f" {where}!"):
            self.warned = None, 0

    def _show_warning(self, area):
        """Says for a while that a combination was picked with a rune to look out for."""
        text, when = self.warned
        self.banner.show(text if time.monotonic() - when < WARNING_SECONDS else None, area)

    def _show_marks(self, area):
        """Rings on the game's map where runes were picked, by anyone in the party."""
        name, words = self.tracker.name, {}
        for choice in self.tracker.choices:
            names = [name(rune) or "Unnamed rune" for rune in choice["carried"]]
            words[choice["id"]] = [(n, GOLD if n == "Opulent" else VIOLET if n in PURPLE else FG) for n in names]
        shown, wanted = self._marks_shown(), self.prices.settings["blasts"]
        _, fired = self.tracker.explosives()
        path = self.map.path if shown and (wanted == "always" or wanted == "fired" and fired) else []
        if fired and any(path):         # now the order matters, not what was picked
            shown = False
        covered = self.marks.show(self.map.places if shown else {}, words, area) + self.blast_path.show(path, area)
        for window in (self.root, self.labels.window, self.ranks.window, self.banner.window, self.settings,
                       self.party_window, self.reasons):
            if window and window.winfo_exists() and window.winfo_viewable():
                x, y = window.winfo_rootx(), window.winfo_rooty()
                covered.append((x, y, x + window.winfo_width(), y + window.winfo_height()))
        self.map.covers = covered

    def _draw(self):
        for w in self.body.winfo_children():
            w.destroy()
        t = self.tracker
        self.pictures = []       # tk drops images nobody references
        if not t.choices:
            tk.Label(self.body, text="No runes carried yet", bg=BG, fg=FG, font=("Segoe UI", 10)).pack(anchor="w")
        for n, choice in enumerate(t.choices):
            line = tk.Frame(self.body, bg=BG)
            line.pack(fill="x", pady=3)
            tk.Label(line, text=n + 1, bg=BG, fg=DIM, width=2, font=("Segoe UI", 9)).pack(side="left")
            self._button(line, "✕", lambda id=choice["id"]: t.remove(id)).pack(side="right", padx=(8, 0))
            info = tk.Frame(line, bg=BG)
            names = tk.Frame(info, bg=BG)
            names.pack(anchor="w")
            for i, rune in enumerate(choice["carried"]):
                if i:
                    tk.Label(names, text="+", bg=BG, fg=DIM, font=("Segoe UI", 10)).pack(side="left", padx=2)
                if rune == "=":             # a party member's, and without a name there too
                    tk.Label(names, text="Unnamed rune", bg=BG, fg=DIM, font=("Segoe UI", 10)).pack(side="left")
                    continue
                if rune.startswith("="):
                    tk.Label(names, text=t.name(rune), bg=BG, fg=FG, font=("Segoe UI", 10, "bold")).pack(side="left")
                    continue
                if not t.name(rune):        # only a rune without a name needs its picture
                    self._picture(names, t.runes.get(rune), 30).pack(side="left", padx=(0, 4))
                name = self._button(names, t.name(rune) or "Name this rune", lambda r=rune: self._rename(r), opens=True)
                name.config(font=("Segoe UI", 10, "bold"))
                if t.name(rune):
                    name.config(fg=FG)
                    name.bind("<Leave>", lambda e: e.widget.config(fg=FG))
                name.pack(side="left")
            if not choice["carried"]:
                tk.Label(names, text="No rune carried", bg=BG, fg=DIM, font=("Segoe UI", 10)).pack(anchor="w")
            if t.unwanted(choice):
                tk.Label(names, text="⚠ " + ", ".join(t.unwanted(choice)), bg=RED, fg=WHITE, padx=4,
                         font=("Segoe UI", 9, "bold")).pack(side="left", padx=(8, 0))
            loot = tk.Frame(info, bg=BG)
            loot.pack(anchor="w")
            if choice["reward"]:
                self._picture(loot, read_picture(t.folder / choice["reward"]), 20).pack(side="left")
            else:                           # picked by another party member
                tk.Label(loot, text=choice.get("loot") or ("Loot not read" if "loot" in choice else ""), bg=BG, fg=FG,
                         font=("Segoe UI", 10)).pack(side="left")
            price = self.prices.price(choice["loot"]) if "loot" in choice else "…"
            tk.Label(loot, text=price, bg=BG, fg=GOLD if price[:1].isdigit() or price[:1] == "<" else DIM,
                     font=("Segoe UI", 10, "bold")).pack(side="left", padx=(8, 0))
            info.pack(side="left", padx=6)

        self._draw_total()
        self._draw_table()

    def _draw_total(self):
        """What all the loot in the list is worth together."""
        for w in self.total.winfo_children():
            w.destroy()

        def show(text, color=FG, **more):
            tk.Label(self.total, text=text, bg=PANEL, fg=color, font=("Segoe UI", 11, "bold"), **more
                     ).pack(side="left", padx=(8, 0), pady=5)

        show("Map total", GOLD)
        if not self.prices.updated():
            show("no prices yet", DIM)
            return
        divine, small, missing = self.prices.total(c["loot"] for c in self.tracker.choices if "loot" in c)
        for amount, unit in ((divine, "div"), (small, self.prices.small)):
            picture = currency_picture(self.root, self.prices.icon(unit), 24, PANEL)
            self.pictures.append(picture)
            if picture:
                show(f" {amount}", image=picture, compound="left")
            else:
                show(f"{amount} {unit}")
        if missing:
            tk.Label(self.total, text=f"+ {missing} without a price", bg=PANEL, fg=DIM, font=("Segoe UI", 9)
                     ).pack(side="left", padx=8)

    def _draw_table(self):
        """Runes still needed on the left, runes carried in this expedition on the right."""
        for w in self.table.winfo_children():
            w.destroy()
        groups, unnamed = self.tracker.need_have()
        # Each side is a list of groups of (text, color); a line separates the groups.
        need = [[(name, VIOLET if name in PURPLE else FG) for name, n in g if not n] for g in groups]
        have = [[(f"{name} ×{n}" if n > 1 else name, VIOLET if name in PURPLE else FG)
                 for name, n in g if n] for g in groups]
        if unnamed:
            have.append([(f"{unnamed} not named yet", DIM)])
        for column, (title, side) in enumerate((("Need", need), ("Have", have))):
            box = tk.Frame(self.table, bg=BG)
            box.grid(row=0, column=2 * column, sticky="n")
            count = sum(len(g) for g in side) - (title == "Have" and bool(unnamed))
            tk.Label(box, text=f"{title} ({count})", bg=PANEL, fg=GOLD, width=16, anchor="w", padx=4,
                     font=("Segoe UI", 10, "bold")).pack(fill="x", pady=(0, 2))
            for i, group in enumerate(g for g in side if g):
                if i:
                    tk.Frame(box, bg=LINE, height=1).pack(fill="x", pady=2)
                for text, color in group:
                    tk.Label(box, text=text, bg=BG, fg=color, anchor="w", padx=4, pady=0, bd=0,
                             font=("Segoe UI", 9)).pack(fill="x")
        tk.Frame(self.table, bg=LINE, width=1).grid(row=0, column=1, sticky="ns", padx=4)

    def _picture(self, parent, image, height):
        if image is None:
            return tk.Label(parent, text="?", bg=BG, fg=DIM)
        width = max(1, round(image.shape[1] * height / image.shape[0]))
        image = cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)
        photo = tk.PhotoImage(master=self.root, data=base64.b64encode(cv2.imencode(".png", image)[1].tobytes()))
        self.pictures.append(photo)
        return tk.Label(parent, image=photo, bg=BG, bd=0)

    def _rename(self, rune):
        name = simpledialog.askstring("Rune name", "Name for this rune:", parent=self.root,
                                      initialvalue=self.tracker.name(rune) or "")
        if name is not None:
            self.tracker.rename(rune, name)


def data_folder():
    """Where the list, names and settings are kept. An update replaces the program's own folder."""
    if INSTALLED:
        return Path(os.environ["LOCALAPPDATA"]) / "Expedition Tracker"
    return Path(__file__).parent / "data"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", help="try a saved screenshot instead of the game; picks its first row")
    parser.add_argument("--relay", help="address of another relay for parties and prices, such as a test one")
    parser.add_argument("--data", default=data_folder(), help="where runes are saved")
    args = parser.parse_args()
    if INSTALLED:           # it has no console to print to
        folder = Path(args.data)
        folder.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = open(folder / "log.txt", "w", encoding="utf-8", buffering=1)
    if args.image:
        frame = read_picture(args.image)
        if frame is None:
            sys.exit(f"Can't read {args.image}")
        tracker = Tracker(args.data)
        rows = tracker.detector.search(frame)
        print(f"{len(rows)} row(s) found")
        for r in rows:
            print(f"  {len(r.tiles)} runes, carried: slot {[i + 1 for i, t in enumerate(r.tiles) if t.carried]}")
            print("    " + ", ".join(closest(tracker.known, t.image, NAMED) or "?" for t in r.tiles))
        if rows:
            tracker.scan(frame)
            tracker.click((rows[0].x + 5) / tracker.detector.scale, (rows[0].y + 5) / tracker.detector.scale)
        Overlay(tracker, relay=args.relay).root.mainloop()
    elif sys.platform != "win32":
        sys.exit("The live overlay needs Windows. Use --image to try a screenshot.")
    else:
        game = Game()       # sets DPI awareness, so before any window exists
        Overlay(Tracker(args.data), game, args.relay).root.mainloop()


if __name__ == "__main__":
    main()

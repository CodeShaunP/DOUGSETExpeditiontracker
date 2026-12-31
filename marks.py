"""The marks on the game's map: a ring around each picked remnant and the names of the runes it carries.
After detonating, the explosives in their order instead.

Only to look at: clicks go through them to the game. `Marks` draws, and `MapWatch` keeps finding the map.
"""
import threading
import time
import tkinter as tk
import tkinter.font
import traceback

import numpy as np

from gamemap import HEIGHT, Follower, blast_id, paused, shrink, view
from labels import AWAY, CLEAR
from screen import screenshots

BACK, PLUS = "#17130f", "#95876f"
LOOK_SECONDS = .08          # between two looks at the map
IDLE_SECONDS = .25          # while there is none on the screen
FADE_SECONDS = .4           # marks stay this long when the map isn't found for a moment
PANEL_SECONDS = 1.0         # a panel counts as open this long after it was last seen
PATH, NUMBER = "#ff8c2e", "#ffffff"
RADIUS, TEXT = 7, 10        # of the ring, and height of the letters, in pixels of a 720 high game


class MapWatch:
    """Finds the map again and again, on a thread of its own."""

    def __init__(self, tracker, game, wanted):
        self.tracker, self.game, self.wanted = tracker, game, wanted
        self.follower = Follower()
        self.picked = []            # ids of picks that need a place, from the window's thread
        self.covers = []            # screen rectangles of this program's own windows
        self.places = {}            # id: place on the screen
        self.path = []              # places of the explosives on the screen, None for one that isn't known
        self.paused = False         # the game's own menu is open
        self.error = None
        self._seen = self._tried = 0.0

    def loop(self):
        with screenshots() as screen:
            while True:
                start = time.monotonic()
                try:
                    found = self.look(lambda area: np.asarray(screen.grab(area))[:, :, :3])
                    self.error = None
                except Exception as e:      # the list still works without the marks
                    traceback.print_exc()
                    self.error, found = f"Can't follow the map: {e}", False
                    self.places, self.path = {}, []
                time.sleep(max(.02, (LOOK_SECONDS if found else IDLE_SECONDS) - (time.monotonic() - start)))

    def look(self, grab):
        """One look at the screen. Returns whether the map is there."""
        area = self.game.area() if self.wanted() else None
        if not area:
            self.places, self.path = {}, []
            if not self.wanted():
                self.picked.clear()
            return False
        left, top, right, bottom = view(area["width"], area["height"])
        left, top = left + area["left"], top + area["top"]
        scale = area["height"] / HEIGHT
        covers = list(self.covers)
        part = np.ascontiguousarray(grab({"left": left, "top": top, "width": round(right - left + area["left"]),
                                          "height": round(bottom - top + area["top"])}))
        now, part = time.monotonic(), shrink(part)
        self.paused = paused(part)
        if self.paused:         # it covers the map, which stays where it is meanwhile
            self.places, self.path = {}, []
            return True
        covered = [((a - left) / scale, (b - top) / scale, (c - left) / scale, (d - top) / scale)
                   for a, b, c, d in {*covers, *self.covers}]
        follower = self.follower
        panel = now - self.tracker.panel_seen < PANEL_SECONDS
        found = follower.see(part, now, covered, panel)
        while self.picked:
            follower.pick(self.picked.pop(0), now)
        with self.tracker.lock:
            spots = {c["id"]: c.get("spot") for c in self.tracker.choices}
        blasts, _ = self.tracker.explosives()
        blast_spots = {id: b["spot"] for b in blasts if b and (id := blast_id(b))}
        follower.forget({*spots, *blast_spots})
        if found:
            self._seen = now
            self.places = {id: (left + x * scale, top + y * scale) for id, (x, y) in follower.marks().items()}
            self.path = [p and (left + p[0] * scale, top + p[1] * scale) for p in follower.blasts(blasts)]
        elif now - self._seen > FADE_SECONDS:
            self.places, self.path = {}, []
        if now - self._tried > .3 and not panel:
            self._tried = now
            for id, spot in spots.items():
                if not spot and (text := follower.spot(id)):
                    self.tracker.set_spot(id, text)
            for i, blast in enumerate(blasts):
                if blast and not blast.get("spot") and (text := follower.blast_spot(blasts, i)):
                    self.tracker.set_blast_spot(blast, text)
            follower.look_for({**{id: spot for id, spot in spots.items() if spot}, **blast_spots})
        return found


class Mark:
    """One ring with its words, in a small window that moves along."""

    def __init__(self, root, keep_focus):
        self.window = window = tk.Toplevel(root, bg=CLEAR)
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        try:
            window.attributes("-transparentcolor", CLEAR)
            window.attributes("-alpha", .92)
        except tk.TclError:
            pass                # only Windows has this
        self.canvas = tk.Canvas(window, bg=CLEAR, highlightthickness=0, width=1, height=1)
        self.canvas.pack()
        self.drawn = self.at = None
        self.size = self.ring = 0, 0
        # Moved away rather than withdrawn: showing a withdrawn window can take focus from the game.
        window.geometry(AWAY)
        window.update_idletasks()
        keep_focus(window)

    def draw(self, words, scale, left, ring_color):
        """`words` is a list of (text, color). They stand to the `left` of the ring or to its right."""
        if (words, scale, left) == self.drawn:
            return
        self.drawn = words, scale, left
        canvas = self.canvas
        canvas.delete("all")
        font = tkinter.font.Font(self.window, family="Segoe UI", size=-max(9, round(TEXT * scale)), weight="bold")
        radius, line, pad = round(RADIUS * scale), max(1, round(scale)), round(4 * scale)
        parts = [p for i, word in enumerate(words) for p in ([(" + ", PLUS)] if i else []) + [word]]
        text = sum(font.measure(t) for t, _ in parts)
        ring = 2 * (radius + 2 * line) + 1
        strip = text + 2 * pad if words else 0
        height = max(ring, font.metrics("linespace") + line)
        gap = pad // 2 if words else 0
        width = ring + gap + strip
        x = width - ring // 2 - 1 if left else ring // 2
        y = height // 2
        for wide, color in ((3 * line, BACK), (line, ring_color)):
            canvas.create_oval(x - radius, y - radius, x + radius, y + radius, outline=color, width=wide)
        at = 0 if left else ring + gap
        if words:
            canvas.create_rectangle(at, 0, at + strip, height, fill=BACK, width=0)
        at += pad
        for t, color in parts:
            canvas.create_text(at, y, text=t, anchor="w", fill=color, font=font)
            at += font.measure(t)
        canvas.config(width=width, height=height)
        self.size, self.ring, self.at = (width, height), (x, y), None

    def move(self, x, y):
        at = round(x) - self.ring[0], round(y) - self.ring[1]
        if at != self.at:
            self.at = at
            self.window.geometry(f"{self.size[0]}x{self.size[1]}+{at[0]}+{at[1]}")

    def hide(self):
        if self.at:
            self.at = None
            self.window.geometry(AWAY)

    @property
    def box(self):
        return self.at and (*self.at, self.at[0] + self.size[0], self.at[1] + self.size[1])


class Path:
    """The explosives in the order they go off: numbers joined by arrows, in one window that moves along."""

    def __init__(self, root, keep_focus):
        self.mark = Mark(root, keep_focus)
        self.drawn = None

    def show(self, places, area):
        """`places` are the explosives' on the screen, or None for one that isn't known. Returns what is covered."""
        known = [(i + 1, *p) for i, p in enumerate(places) if p] if area else []
        if not known:
            self.mark.hide()
            return []
        scale = area["height"] / HEIGHT
        radius = round(8 * scale)
        edge = radius + round(3 * scale)
        left, top = min(x for _, x, _ in known) - edge, min(y for _, _, y in known) - edge
        # Whole pixels from one to the next, so that following the map doesn't draw it anew each time.
        shape = [(n, round(x - known[0][1]), round(y - known[0][2])) for n, x, y in known], scale
        if self.drawn is None or self.drawn[1] != scale or [n for n, *_ in self.drawn[0]] != [n for n, *_ in shape[0]] \
                or any(abs(a - b) > 1 for old, new in zip(self.drawn[0], shape[0]) for a, b in zip(old, new)):
            self.drawn = shape
            self._draw([(n, x - left, y - top) for n, x, y in known], scale, radius, edge)
        self.mark.move(known[0][1], known[0][2])
        x, y = self.mark.at
        return [(x + a - edge, y + b - edge, x + a + edge, y + b + edge) for _, a, b in self.points]

    def _draw(self, points, scale, radius, edge):
        canvas, line = self.mark.canvas, max(2, round(1.6 * scale))
        canvas.delete("all")
        self.points = points = [(n, round(x), round(y)) for n, x, y in points]
        for (n, x, y), (m, a, b) in zip(points, points[1:]):
            far = np.hypot(a - x, b - y)
            if far <= 2 * radius + 2:
                continue
            dx, dy = (a - x) / far * (radius + 1), (b - y) / far * (radius + 1)
            for wide, color, tip in ((line + 2, BACK, 0), (line, PATH, 1)):
                canvas.create_line(x + dx, y + dy, a - dx, b - dy, fill=color, width=wide,
                                   dash=() if m == n + 1 else (4, 4), arrow="last" if tip else "none",
                                   arrowshape=(5 * line // 2, 3 * line, 3 * line // 2))
        font = tkinter.font.Font(self.mark.window, family="Segoe UI", size=-max(9, round(TEXT * scale)), weight="bold")
        for n, x, y in reversed(points):        # the first ones on top
            canvas.create_oval(x - radius, y - radius, x + radius, y + radius, fill=BACK, outline=PATH, width=line)
            canvas.create_text(x, y, text=n, fill=NUMBER, font=font)
        size = max(x for _, x, _ in points) + edge, max(y for _, _, y in points) + edge
        canvas.config(width=size[0], height=size[1])
        self.mark.size, self.mark.ring, self.mark.at = size, points[0][1:], None


class Marks:
    def __init__(self, root, keep_focus, ring_color):
        self.root, self.keep_focus, self.ring_color = root, keep_focus, ring_color
        self.marks = {}         # id: Mark
        self.spare = []
        self.boxes = []         # where they are on the screen
        self.before = []        # and were just before that: a screenshot may still show it

    def show(self, places, words, area):
        """`places` is {id: (x, y)} on the screen and `words` {id: [(text, color)]}. Returns what is covered."""
        inside = {}
        for id, (x, y) in places.items():
            if id in words and area and (area["left"] < x < area["left"] + area["width"]
                                         and area["top"] < y < area["top"] + area["height"]):
                inside[id] = x, y
        for id in [i for i in self.marks if i not in inside]:
            mark = self.marks.pop(id)
            mark.hide()
            self.spare.append(mark)
        taken = [(x - 12, y - 12, x + 12, y + 12) for x, y in inside.values()]
        for id, (x, y) in inside.items():
            mark = self.marks.get(id)
            if not mark:
                mark = self.marks[id] = self.spare.pop() if self.spare else Mark(self.root, self.keep_focus)
            for left in (False, True, False):       # the other side if something is in the way there
                mark.draw(words[id], area["height"] / HEIGHT, left, self.ring_color)
                a, b = x - mark.ring[0], y - mark.ring[1]
                box = a, b, a + mark.size[0], b + mark.size[1]
                own = x - 12, y - 12, x + 12, y + 12
                if not any(t != own and box[0] < t[2] and t[0] < box[2] and box[1] < t[3] and t[1] < box[3]
                           for t in taken):
                    break
            taken.append(box)
            mark.move(x, y)
        boxes = [m.box for m in self.marks.values()]
        if boxes != self.boxes:
            self.before, self.boxes = self.boxes, boxes
        return self.boxes + self.before

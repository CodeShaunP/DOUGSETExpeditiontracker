"""Reads the rumours in the atlas's Uncharted Waters box and draws the rank of each one beside it.

The box is found by its "Island Rumours" banner; the rumours stand below that at fixed distances.
Only to look at: clicks go through the ranks to the game.
"""
import re
import time
import tkinter as tk
import tkinter.font
import traceback
from difflib import SequenceMatcher
from pathlib import Path

import cv2
import numpy as np

from labels import AWAY, CLEAR, STRIP
from pictures import read_picture
from reader import read_line

# Best first: rank, rumour, the zone it means and why it has that rank. Any other rumour gets "?".
TABLE = [
    ("S", "Fallen stars...", "Moor of Fallen Skies",
     "The best Remnant rumour: a Grand Expedition with buffed Remnants, including a 10-rune one."),
    ("S", "Unknown ruins...", "Exhumed Ruins",
     "Blasting all three leylines activates a Precursor Tower that reveals a free region, so the Logbook pays for "
     "itself."),
    ("S", "Origin of the fall...", "Obscure Island",
     "Olroth and his Shattered Triskelion, the item you need for the Aberration."),
    ("A", "End of the circle...", "Sprawling Jungle", "Medved, the Fallen Seer, a boss worth farming."),
    ("A", "Endless cliffs", "Craggy Peninsula",
     "Maps and Grand Expeditions with more item rarity and extra Rogue Exiles."),
    ("A", "Sulphite!", "Scorched Cay", "More item rarity, plus a hidden boss you can free to eat sulphite deposits."),
    ("A", "Bleak and awful...", "Barren Atoll", "Several extra Strongboxes, buried and in a Smuggler's Den."),
    ("A", "Reflective waters...", "The Fractured Lake", "A unique map with a special ring base at the end."),
    ("A", "A good fellow...", "Moment of Zen", "The Nameless Seer, who grants a random unique item."),
    ("A", "Crazed Chieftain...", "The Jade Isles",
     "A map boss with a chance at the Rakiata's Flow Lineage support, but the map can be failed on death."),
    ("B", "Cold as ice...", "Frigid Bluffs",
     "Vaal relics add old Expedition buffs and rewards to the chain, and bosses wait frozen in ice: good, but only "
     "for a strong build."),
    ("B", "Somethin' fishy...", "Bleached Shoals",
     "Clam chests with Pearlescent Amulets (elemental resistances), worth it if the amulets sell."),
    ("B", "Warm but risky...", "Grazed Prairie", "Azmeri wisps, experience, Beyond and hoards: a fine all-round zone."),
    ("B", "It's dry at least...", "Sloughed Gully", "Several Woodman's Locker chests behind stronger monsters."),
    ("B", "Nothin' to drink...", "Stagnant Basin", "Oil derricks with large explosions, fine but nothing special."),
    ("B", "All that glitters...", "Castaway", "A unique map with a huge amount of gold, best when you need gold."),
    ("C", "The last to fall...", "Mournful Cliffside", "Vorana: needed for the quest, later only if her drops sell."),
    ("C", "Wild roaming free...", "Lush Isle",
     "More experience, Coalesced Corruption and totems: good for levelling, weak for profit."),
    ("C", "Almost paradise.", "Untainted Paradise", "Extra experience but no item drops, so only for experience."),
    ("D", "Stardrinker...", "Secluded Temple",
     "Uhtred with only a small chance at the Drained Mana Rune, rarely worth the Logbook."),
]
COLORS = {"S": "#ff8c1a", "A": "#ffd34d", "B": "#3fe04f", "C": "#5aa9ff", "D": "#c77dff", "?": "#a8a8a8"}
ALIKE = .75                 # of the letters; two different rumours share 0.6 at most

# All in pixels of a 1440 high game, from the middle of the banner.
ROWS = 3                    # the box never shows more rumours
FIRST, PITCH = 58, 61       # to the middle of the first rumour, and from one to the next
HALF = 28                   # half the height of a rumour's line
LEFT, RIGHT = -165, 225     # the part of a line with the words; the rank is left of that
RANK, SIZE = -195, 44       # middle and size of a rank

SCORE = .75                 # the real banner scores 0.9 and up
COARSE = .55                # enough at a quarter of the size to look closer
SIZES = sorted((1.04 ** k for k in range(-15, 13)), key=lambda s: abs(s - 1))
TRIES = 4                   # sizes to try in one look, besides the known one
LOOK_SECONDS = .1

_BANNER = read_picture(Path(__file__).parent / "assets" / "rumours.png", cv2.IMREAD_GRAYSCALE)
_QUARTER = cv2.resize(_BANNER, None, fx=.25, fy=.25, interpolation=cv2.INTER_AREA)


def _letters(text):
    return re.sub(r"[^a-z]", "", text.lower())


_KNOWN = {_letters(rumour): rank for rank, rumour, _, _ in TABLE}


def rank_of(text):
    """The rank of a rumour as it was read, "?" if it has none, or None if this is no rumour at all."""
    text = _letters(text)
    if len(text) < 4:
        return None
    alike, best = max((SequenceMatcher(None, text, known, autojunk=False).ratio(), known) for known in _KNOWN)
    return _KNOWN[best] if alike >= ALIKE else "?"


def _resize(image, scale):
    if abs(scale - 1) < .002:
        return image
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)


def _match(gray, template):
    """(score, x, y) of the best match."""
    if gray.shape[0] < template.shape[0] or gray.shape[1] < template.shape[1]:
        return -1.0, 0, 0
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED))
    return score, x, y


class Rumours:
    """What the box shows in one screenshot after another."""

    def __init__(self):
        self.size = None        # of the box compared to a 1440 high game's, once known
        self._next = 0
        self._lines = []        # (picture, rank) of the last look, so that nothing is read twice

    def see(self, frame):
        """[(x, y, rank)] for the rumours in a BGR frame, in its pixels: the middle of where the rank goes."""
        banner = self._find(frame)
        if not banner:
            self._lines = []
            return []
        x, y = banner
        scale = self.size * frame.shape[0] / 1440           # frame pixels per normal pixel
        lines, found = [], []
        for i in range(ROWS):
            middle = FIRST + i * PITCH
            top, bottom = (round(y + (middle + d) * scale) for d in (-HALF, HALF))
            left, right = (round(x + d * scale) for d in (LEFT, RIGHT))
            line = frame[max(0, top):bottom, max(0, left):right]
            if bottom > frame.shape[0] or not line.size or np.median(line.max(axis=2)) < 60:
                break           # the paper ends
            line = cv2.resize(line, (RIGHT - LEFT, 2 * HALF), interpolation=cv2.INTER_AREA)
            rank = self._read(line)
            lines.append((line, rank))
            if rank:
                found.append((x + RANK * scale, y + middle * scale, rank))
        self._lines = lines
        return found

    def _read(self, line):
        for old, rank in self._lines:
            # Without a rank, it may have been read badly while the box was still appearing.
            if rank not in (None, "?") and cv2.matchTemplate(line, old[3:-3, 3:-3], cv2.TM_CCOEFF_NORMED).max() > .95:
                return rank
        return rank_of(read_line(line))

    def _find(self, frame):
        """Middle of the banner in the frame, or None."""
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        normal = 1440 / frame.shape[0]
        # Most looks find no box, so they only try a few sizes, on a small picture.
        small = _resize(gray, normal / 4)
        sizes = [self.size] if self.size else []
        for _ in range(TRIES):
            sizes.append(SIZES[self._next])
            self._next = (self._next + 1) % len(SIZES)
        for size in sizes:
            score, x, y = _match(_resize(small, 1 / size), _QUARTER)
            if score < COARSE:
                continue
            # The same place in the frame, with room for the size to be a bit off.
            scale = size / normal
            h, w = _BANNER.shape
            left, top = max(0, round((4 * x - 20) * scale)), max(0, round((4 * y - 12) * scale))
            part = gray[top:round((4 * y + h + 12) * scale), left:round((4 * x + w + 20) * scale)]
            fine = [size] if size == self.size else [size * (1 + k / 100) for k in range(-4, 5)]
            (score, x, y), size = max((_match(_resize(part, normal / s), _BANNER), s) for s in fine)
            if score >= SCORE:
                self.size = size
                scale = size / normal
                return left + (x + w / 2) * scale, top + (y + h / 2) * scale
        return None


class RumourWatch:
    """Looks for the box in the overlay's screenshots, on a thread of its own."""

    def __init__(self, frame, wanted):
        """`frame` gives the last screenshot or None, `wanted` whether to look at it."""
        self.frame, self.wanted = frame, wanted
        self.rumours = Rumours()
        self.found = []
        self.error = None

    def loop(self):
        last = None
        while True:
            frame = self.frame() if self.wanted() else None
            if frame is None:
                self.found = []
            elif frame is not last:
                try:
                    self.found, self.error = self.rumours.see(frame), None
                except Exception as e:      # the rest works without it
                    traceback.print_exc()
                    self.found, self.error = [], f"Can't read rumours: {e}"
                    time.sleep(5)
            last = frame
            time.sleep(LOOK_SECONDS)


class Ranks:
    """The ranks on the screen, in one see-through window."""

    def __init__(self, root):
        self.window = window = tk.Toplevel(root, bg=CLEAR)
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        try:
            window.attributes("-transparentcolor", CLEAR)
        except tk.TclError:
            pass                # only Windows has this
        self.canvas = tk.Canvas(window, bg=CLEAR, highlightthickness=0, width=1, height=1)
        self.canvas.pack()
        self._shown = None
        # Moved away rather than withdrawn: showing a withdrawn window can take focus from the game.
        window.geometry(AWAY)
        window.update_idletasks()

    def show(self, found, area, size):
        """`found` is what Rumours.see() returned, for a game in the screen rectangle `area`."""
        if (found, area) == self._shown:
            return
        self._shown = found, area
        self.canvas.delete("all")
        if not found or not area:
            self.window.geometry(AWAY)
            return
        side = max(12, round(SIZE * size * area["height"] / 1440))
        font = tkinter.font.Font(self.window, family="Segoe UI", size=-round(side * .75), weight="bold")
        first = found[0][1]
        for _, y, rank in found:
            top = round(y - first)
            self.canvas.create_rectangle(1, top + 1, side - 2, top + side - 2, fill=STRIP, outline=COLORS[rank],
                                         width=max(1, side // 20))
            self.canvas.create_text(side // 2, top + side // 2, text=rank, fill=COLORS[rank], font=font)
        height = round(found[-1][1] - first) + side
        self.canvas.config(width=side, height=height)
        self.window.geometry(f"{side}x{height}+{area['left'] + round(found[0][0] - side / 2)}"
                             f"+{area['top'] + round(first - side / 2)}")

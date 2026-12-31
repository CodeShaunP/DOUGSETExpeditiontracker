"""Reads the slot beside the skills that explosives are placed from: how many are left, and whether one is down.

The arrow beside the number takes the last one back. It is grey before one is placed, and again once they went off.
Everything here is in pixels of a 720 high game.
"""
import re
import threading
import time
import traceback
from pathlib import Path

import cv2
import numpy as np

from pictures import read_picture
from reader import read_line
from screen import screenshots

HEIGHT = 720
RIGHT, WIDE, HIGH = 490, 190, 130           # the part of the screen with the slot, from its right and bottom edge
SIZES = [1, .95, 1.05, .9, 1.1, .85, 1.15]
SLOT_SCORE = .8             # the slot scores .9 and up, other places below .5
NUMBER = -3, -34, 25, -8    # from the picture's corner to the box with the number, and to the undo arrow
ARROW = 31, -31, 50, -10
LIT = 60                    # the arrow's brightness is over 90 when something can be undone, else below 40
DIM = 165                   # the number is brighter than 220, but only 116 when none are left
SAME = 3                    # a box with the same number differs less than this
LOOK_SECONDS, IDLE_SECONDS = .1, .6
CLICK_SECONDS = 6           # an explosive lands where the last click was, at most this long before

_ASSETS = Path(__file__).parent / "assets"
_SLOT = read_picture(_ASSETS / "explosives.png", cv2.IMREAD_GRAYSCALE)

def slot_part(width, height):
    """(left, top, right, bottom) of the part of a game screen the slot is in."""
    s = height / HEIGHT
    return max(0, round(width - RIGHT * s)), round(height - HIGH * s), round(width - (RIGHT - WIDE) * s), height


def _resize(picture, scale):
    return cv2.resize(picture, None, fx=scale, fy=scale,
                      interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)


def _match(picture, word):
    if picture.shape[0] < word.shape[0] or picture.shape[1] < word.shape[1]:
        return -1.0, (0, 0)
    _, score, _, place = cv2.minMaxLoc(cv2.matchTemplate(cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY), word,
                                                         cv2.TM_CCOEFF_NORMED))
    return score, place


class Slot:
    """Reads the slot in one screenshot after the other."""

    def __init__(self, read=read_line):
        self.read = read
        self.sizes = list(SIZES)
        self._box = self._number = None     # what was read last, and the picture it was in

    def look(self, part, height):
        """(how many are left, whether one can be undone), or None while the slot isn't there or can't be read.

        `part` is a screenshot of `slot_part`, `height` the game's.
        """
        for size in self.sizes:
            image = _resize(part, HEIGHT / height / size)
            score, (x, y) = _match(image, _SLOT)
            if score >= SLOT_SCORE:
                break
        else:
            return None
        self.sizes.sort(key=lambda s: s != size)
        number, arrow = (image[max(0, y + t):max(0, y + b), max(0, x + l):max(0, x + r)]
                         for l, t, r, b in (NUMBER, ARROW))
        if number.shape[:2] != (NUMBER[3] - NUMBER[1], NUMBER[2] - NUMBER[0]) or not arrow.size:
            return None
        if self._box is None or cv2.absdiff(self._box, number).mean() > SAME:
            # Read at two sizes, as one wrong number would undo what was placed.
            texts = {self.read(_resize(number, s)) for s in (3, 4)} if number[5:-5, 5:-5].max() > DIM else {"0"}
            text = texts.pop()
            if texts or not re.fullmatch(r"\d{1,2}", text):
                return None
            self._box, self._number = number, int(text)
        return self._number, float(np.percentile(arrow.max(axis=2), 75)) > LIT


class SlotWatch:
    """Looks at the slot again and again, on a thread of its own, and tells the tracker what it says."""

    def __init__(self, tracker, game, follower, wanted):
        self.tracker, self.game, self.follower, self.wanted = tracker, game, follower, wanted
        self.slot = Slot()
        self.aims = []              # (when, what it may have placed) of the last clicks, from the window's thread
        self.seen = None            # what the slot said last
        self.error = None

    def clicked(self, x, y, width, height, now):
        """A click on the game, at game pixel x, y. The next explosive may be there."""
        s = HEIGHT / height
        self.aims = [*self.aims, (now, self.follower.aim((x - width / 2) * s, y * s))][-5:]

    def loop(self):
        with screenshots() as screen:
            while True:
                try:
                    found = self.look(lambda area: np.asarray(screen.grab(area))[:, :, :3])
                    self.error = None
                except Exception as e:      # the rest still works without it
                    traceback.print_exc()
                    self.error, found = f"Can't read the explosives: {e}", False
                time.sleep(LOOK_SECONDS if found else IDLE_SECONDS)

    def look(self, grab):
        area = self.game.area() if self.wanted() else None
        if not area:
            return False
        left, top, right, bottom = slot_part(area["width"], area["height"])
        seen = self.slot.look(np.ascontiguousarray(grab({
            "left": area["left"] + left, "top": area["top"] + top, "width": right - left, "height": bottom - top})),
            area["height"])
        before, self.seen = self.seen, seen
        if seen is None or seen != before:      # said twice, as a wrong number would undo what was placed
            return seen is not None
        now, aims = time.monotonic(), self.aims
        recent = [aim for when, aim in aims if now - when < CLICK_SECONDS]
        if self.tracker.explosives_left(*seen, recent):
            self.aims = []          # one click places one
        return True

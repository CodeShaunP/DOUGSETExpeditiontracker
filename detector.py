"""Finds Runeshape Combinations rows in a screenshot.

Frames are resized so that a rune tile is always TILE pixels wide, whatever the
game resolution. The anchor is the top edge of the gold frame with its three
spikes; the rest of the row is read off the fixed grid around it. A Remnant that
stands alone carries nothing and has no spikes: there it is the blue frame of the
Remnant's own rune, which every combination has.
"""
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from pictures import read_picture

TILE = 50            # tile width in normalised pixels
PITCH = 60           # tile to tile
ROW_PITCH = 120      # row to row, with the reward below the runes
SHORT_PITCH = 70     # row to row, with the reward beside the runes
MAX_SLOTS = 10
ROW_LEFT, ROW_RIGHT = 9, 721     # row extent relative to the first tile's left edge
ROW_TOP, ROW_BOTTOM, SHORT_BOTTOM = 3, 104, 56     # and relative to the tile's top edge
ANCHOR = (4, 11)     # tile origin minus the template's origin
SPIKE_SCORE = 0.7    # real spikes score 0.85 and up
LOCK_SCORE = 0.8     # needed before trusting a newly found size
OWN_SCORE = 0.84     # for the blue frame: 0.88 and up at the right size, still 0.8 at one 11% off
SAME_RUNE = 0.75     # same rune scores ~0.99, different runes below 0.4
GUESS = 50 / 1440    # expected tile width / window height; other sizes are searched

_TEMPLATE = read_picture(Path(__file__).parent / "assets" / "spikes.png", cv2.IMREAD_GRAYSCALE)
_HALF = cv2.resize(_TEMPLATE, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
_OWN = read_picture(Path(__file__).parent / "assets" / "own.png", cv2.IMREAD_GRAYSCALE)     # how blue the frame is
_OWN_HALF = cv2.resize(_OWN, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
OWN_ANCHOR = (1, 2)  # tile origin minus that template's origin


@dataclass
class Tile:
    image: np.ndarray    # BGR interior of the tile, frame excluded
    carried: bool        # has the spikes


@dataclass
class Row:
    x: int               # first tile, normalised pixels
    y: int
    tiles: list
    reward: np.ndarray   # picture of the reward text
    short: bool = False  # the reward is beside the runes
    loot: str | None = None     # the reward as text, once read
    read: bool = False   # `loot` belongs to this very picture
    clear: np.ndarray | None = None     # the reward's picture when all of it was read, without a tooltip over it

    @property
    def reward_middle(self):
        """Height of the middle of the reward text."""
        return self.y + (25 if self.short else 79)

    def contains(self, x, y):
        bottom = SHORT_BOTTOM if self.short else ROW_BOTTOM
        return (self.x - ROW_LEFT <= x <= self.x + ROW_RIGHT
                and self.y - ROW_TOP <= y <= self.y + bottom)

    @property
    def carried(self):
        return [t.image for t in self.tiles if t.carried]


def similarity(a, b):
    """1.0 for the same rune; tolerates a few pixels of offset."""
    a = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY)
    b = cv2.cvtColor(b, cv2.COLOR_BGR2GRAY)
    return float(cv2.matchTemplate(a, b[3:-3, 3:-3], cv2.TM_CCOEFF_NORMED).max())


def same_row(a, b):
    return len(a.tiles) == len(b.tiles) and all(
        s.carried == t.carried and similarity(s.image, t.image) >= SAME_RUNE
        for s, t in zip(a.tiles, b.tiles))


def same_picture(a, b):
    """The same reward text, unchanged: nothing moved over it."""
    return a.shape == b.shape and float(cv2.absdiff(a, b).mean()) < 6


def _interior(img, x, y):
    return img[y + 6:y + 44, x + 6:x + 44]


def _edge(img, x, y):
    """How dark the tile's border is against its parchment."""
    v = img[y:y + TILE, x:x + TILE].max(axis=2)
    border = np.concatenate([v[:2].ravel(), v[-2:].ravel(), v[:, :2].ravel(), v[:, -2:].ravel()])
    return float(np.percentile(v[6:44, 6:44], 80) - np.mean(border))


def _is_tile(img, x, y):
    """A dark border around bright parchment with a high-contrast glyph on it."""
    if x < 0 or y < 0 or y + TILE > img.shape[0] or x + TILE > img.shape[1]:
        return False
    v = img[y:y + TILE, x:x + TILE].max(axis=2)
    inner = v[6:44, 6:44]
    sides = [v[:2], v[-2:], v[:, :2], v[:, -2:]]
    border = np.concatenate([s.ravel() for s in sides])
    light = np.percentile(inner, 80)
    # Glyphs give a spread of 36 and up, empty slots 13 and below.
    if inner.std() < 24 or light < 130 or light - np.median(border) < 8:
        return False
    # Reward text can pass for a glyph, but has no frame. The gold outline can hide a side of a
    # real one; the second darkest side still stands out by 30 and up, around text by 16 at most.
    if sorted(light - np.median(s) for s in sides)[-2] < 22:
        return False
    # The light part is parchment: pale, and warmer than grey.
    middle = (inner >= np.percentile(inner, 40)) & (inner <= np.percentile(inner, 80))
    b, g, r = np.median(_interior(img, x, y)[middle], axis=0)
    return r > g and 0.08 < (r - b) / r < 0.55


class Detector:
    def __init__(self):
        self.ratio = None        # tile width / window height, once known
        self._sure = False       # measured again since the panel opened, with the same result
        self._sweep = [GUESS * 1.04 ** k for k in sorted(range(-14, 15), key=abs)]
        self._next = 0
        self._scans = 0
        self.scale = 1.0         # normalised pixels per screen pixel, of the last scan

    def scan(self, frame, previous=()):
        """Rows visible in a BGR frame. `previous` rows fill in for ones a tooltip covers."""
        rows = self._read(frame, self.ratio, previous) if self.ratio else []
        self._scans += 1
        if not rows:
            self._sure = False
        elif not self._sure:
            # Measured while the panel was still opening, the size can be a few percent off. The
            # rows are still found then, but runes further along are cut out beside their middle.
            again = self._refine(frame, self.ratio)
            if again:
                self._sure = abs(again / self.ratio - 1) < 0.007      # _refine itself varies by 0.005
                self.ratio = again
                rows = self._read(frame, again, previous if self._sure else ())
        if rows or (self.ratio and self._scans % 4):
            return rows
        # Nothing at the known size: try one other, now and then, so an idle scan stays cheap.
        ratio = self._sweep[self._next]
        self._next = (self._next + 1) % len(self._sweep)
        found = self._refine(frame, ratio)
        for _ in range(4):
            if not found or abs(found / ratio - 1) < 0.02:
                break
            # The best size was far from the starting one, so look again around it.
            ratio, found = found, self._refine(frame, found)
        if not found:
            return []
        self.ratio = found
        return self._read(frame, found, previous)

    def _read(self, frame, ratio, previous):
        self.scale = TILE / (ratio * frame.shape[0])
        img = self._resize(frame, self.scale)
        return self._share_slot(self._merge(img, self._rows(img, *self._all_anchors(img)), previous))

    def search(self, frame):
        """Scan every size now, for a single still image."""
        for _ in self._sweep:
            rows = self.scan(frame)
            if rows and self.ratio:
                break
        return rows

    @staticmethod
    def _resize(frame, scale):
        if abs(scale - 1) < 0.002:
            return frame
        interp = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
        return cv2.resize(frame, None, fx=scale, fy=scale, interpolation=interp)

    @classmethod
    def _all_anchors(cls, img, threshold=SPIKE_SCORE, own_threshold=OWN_SCORE):
        """The spiked tiles, and only if there are none, the tiles with a blue frame."""
        spiked = cls._anchors(img, threshold)
        return spiked, [] if spiked else cls._own_anchors(img, own_threshold)

    @classmethod
    def _anchors(cls, img, threshold=SPIKE_SCORE):
        """(score, x, y) of the tile inside each spiked frame."""
        return cls._find(img, cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), _TEMPLATE, _HALF, ANCHOR, threshold)

    @classmethod
    def _own_anchors(cls, img, threshold=OWN_SCORE):
        """(score, x, y) of the tile inside each blue frame."""
        b, g, r = cv2.split(img)
        return cls._find(img, cv2.subtract(cv2.min(b, g), r), _OWN, _OWN_HALF, OWN_ANCHOR, threshold)

    @staticmethod
    def _find(img, gray, template, half, offset, threshold):
        """(score, x, y) of the tiles at `offset` from where `template` is in `gray`, a grey version of `img`."""
        th, tw = template.shape
        if img.shape[0] < th or img.shape[1] < tw:
            return []
        # Look at half size first, then check each candidate at full size.
        small = cv2.resize(gray, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
        coarse = cv2.matchTemplate(small, half, cv2.TM_CCOEFF_NORMED)
        found = []
        for _ in range(60):
            _, best, _, (x, y) = cv2.minMaxLoc(coarse)
            if best < threshold - 0.15:
                break
            coarse[max(0, y - 5):y + 6, max(0, x - 10):x + 11] = -1
            left, top = max(0, 2 * x - 4), max(0, 2 * y - 4)
            patch = gray[top:top + th + 9, left:left + tw + 9]
            if patch.shape[0] < th or patch.shape[1] < tw:
                continue
            _, best, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(patch, template, cv2.TM_CCOEFF_NORMED))
            tx, ty = left + x + offset[0], top + y + offset[1]
            if best >= threshold and _is_tile(img, tx, ty) and (
                    _is_tile(img, tx - PITCH, ty) or _is_tile(img, tx + PITCH, ty)):
                found.append((best, tx, ty))
        found.sort(reverse=True)
        return found

    def _refine(self, frame, ratio):
        """The exact size near `ratio`, or None if there is no panel of about that size.

        The spikes look alike over several percent, but a row of tile borders only
        lines up with the grid at the right size.
        """
        height = frame.shape[0]
        scale = TILE / (ratio * height)
        spiked, own = self._all_anchors(self._resize(frame, scale), 0.5, 0.5)
        anchors = spiked or own
        if not anchors:
            return None
        middle = (anchors[0][2] + TILE / 2) / scale
        reach = 1.5 * TILE / scale
        band = frame[max(0, int(middle - reach)):int(middle + reach)]
        best, exact = 0, None
        for k in range(-14, 15):
            r = ratio * (1 + k / 200)
            img = self._resize(band, TILE / (r * height))
            anchors = (self._anchors(img, LOCK_SCORE), []) if spiked else ([], self._own_anchors(img))
            fit = sum(_edge(img, row.x + i * PITCH, row.y)
                      for row in self._rows(img, *anchors) for i in range(len(row.tiles)))
            if fit > best:
                best, exact = fit, r
        return exact

    @staticmethod
    def _rows(img, spiked, own=()):
        spots = {}
        for _, x, y in [*spiked, *own]:
            key = next((k for k in spots if abs(k - y) <= 4), y)
            spots.setdefault(key, []).append(x)
        first = {}
        for y, xs in spots.items():
            x = xs[0]
            for _ in range(MAX_SLOTS):
                if not _is_tile(img, x - PITCH, y):
                    break
                x -= PITCH
            first[y] = x
        # Rows without a spiked rune start in the same column, but may be too short to
        # reach the spiked one.
        left = min(first.values(), default=0)
        carried = {(x, y) for _, x, y in spiked}
        todo = list(first)
        while todo:
            y = todo.pop()
            down = SHORT_PITCH if _is_short(img, left, y) else ROW_PITCH
            for near in (y + down, y - SHORT_PITCH, y - ROW_PITCH):
                if any(abs(k - near) < SHORT_PITCH - 6 for k in first):     # known, or overlaps one
                    continue
                if near < y and _is_short(img, left, near) != (y - near == SHORT_PITCH):
                    continue
                here = [x for x in range(left, left + 4 * PITCH, PITCH) if _is_tile(img, x, near)]
                if len(here) >= 2:
                    first[near] = here[0]
                    spots[near] = []
                    todo.append(near)
        rows = []
        for y, x in sorted(first.items()):
            tiles = []
            for i in range(MAX_SLOTS):
                tx = x + i * PITCH
                if not _is_tile(img, tx, y):
                    break
                tiles.append(Tile(_interior(img, tx, y).copy(), any(abs(tx - a) <= 6 and abs(y - b) <= 4 for a, b in carried)))
            if tiles:
                short = _is_short(img, left, y)
                rows.append(Row(x, y, tiles, _reward(img, x, y, len(tiles), short), short))
        return rows

    @staticmethod
    def _merge(img, rows, previous):
        """Hovering a rune can cover part of a row; keep what was read before that."""
        for old in previous:
            seen = 0
            for i, tile in enumerate(old.tiles):
                now = _interior(img, old.x + i * PITCH, old.y)
                seen += now.shape == tile.image.shape and similarity(now, tile.image) >= SAME_RUNE
            if seen < max(2, len(old.tiles) / 2):
                continue        # scrolled or closed
            new = next((r for r in rows if abs(r.y - old.y) <= 6), None)
            if new and same_row(new, old):
                continue
            if new:
                if len(new.tiles) > len(old.tiles) or (
                        len(new.tiles) == len(old.tiles) and new.carried and len(new.carried) >= len(old.carried)):
                    continue        # the new reading is at least as good
                rows.remove(new)
            rows.append(old)
        return sorted(rows, key=lambda r: r.y)

    @staticmethod
    def _share_slot(rows):
        """The carried slots are the same for every combination of a Remnant.

        The gold outline around the combination under the mouse can hide its
        spikes, so take the slots from the row that shows the most of them.
        """
        def columns(row):
            return [round((row.x + i * PITCH - rows[0].x) / PITCH) for i in range(len(row.tiles))]

        seen = [{c for c, t in zip(columns(r), r.tiles) if t.carried} for r in rows]
        slots = max(seen, key=len, default=set())
        if all(s <= slots for s in seen):       # otherwise they disagree: don't guess
            for r in rows:
                for c, t in zip(columns(r), r.tiles):
                    t.carried = c in slots
        return rows


def _is_short(img, x, y):
    """Is there reward text on the same line as the runes? It always ends at the right edge."""
    spot = img[max(0, y + 8):max(0, y + 44), x + MAX_SLOTS * PITCH + 10:x + 714]
    return spot.size > 0 and int(np.count_nonzero(spot.max(axis=2) < 60)) >= 30


def _reward(img, x, y, runes, short):
    if short:
        # Long text starts right at the end of the last tile's space, so keep a little before it.
        strip = img[y + 4:y + 47, x + runes * PITCH - 4:x + 716]
    else:
        strip = img[max(0, y + 58):y + 101, max(0, x - 2):x + 716]
    if not strip.size:
        return np.zeros((43, 1, 3), np.uint8)
    ink = np.flatnonzero((strip.max(axis=2)[6:-6] < 60).sum(axis=0) >= 2)
    left = max(0, ink[0] - 8) if len(ink) else 0
    return strip[:, left:].copy()

"""Follows the see-through map the game draws over the middle of the screen.

The player always stands at the same place on the screen and the map slides under them. Its lines
are found in each screenshot and compared with a picture of the area that is built up on the way,
so small errors don't add up. Everything here works in pixels of a 720 high game.

A picked remnant is remembered as a "spot": the map's walls around it, as a tiny black and white
drawing. That finds the place again on any map of the same area, also another party member's.
"""
import base64
import secrets
import zlib
from pathlib import Path

import cv2
import numpy as np

from pictures import read_picture

HEIGHT = 720
PLAYER = 0.486              # height of the player's x on the screen; it is in the middle from left to right
LEFT, UP, RIGHT, DOWN = 280, 280, 280, 300      # the part around the player that is looked at
WIDE, HIGH = LEFT + RIGHT, UP + DOWN
HEALTH_BAR = LEFT - 50, UP - 116, LEFT + 51, UP - 95        # drawn over the map and never moves; so does this:
PLAYER_MARK = LEFT - 6, UP - 6, LEFT + 6, UP + 6
HERE = np.array([LEFT, UP], float)

SCORE, LEAD = .2, .05       # the map scores .27 and up with a lead of .1, a screen without it .21 and .04
LOST_SCORE, LOST_LEAD = .25, .08                # asked more when it could be anywhere
CORE = 60                   # left off each side of the screen's part, so that it fits inside the area's picture
STEPS = 30                  # screenshots the picture of an area is the average of
MOVED = 1.5                 # a new screenshot only adds something once the map moved this far
PROVEN = 12                 # and an area is only trusted after moving this far with it
AREAS = 3                   # remembered: the map, and what lies behind a portal

ICON_SCORE = .7             # remnant icons score .75 and up
NEAR = 26                   # a remnant that can be opened has its icon within this distance

REACH = 110                 # of a spot, to each side
SPOT_LONGEST = 1500         # letters; the relay's limit
SPOT_LINES = 250            # fewer pixels of wall than this are not enough to recognize
SPOT_SCORE, SPOT_LEAD = .5, .12
SIZE_STEP = 1.06
SIZES = [SIZE_STEP ** k for k in sorted(range(-12, 13), key=abs)]     # another player's map zoom

# Where on the map a click on the ground is, from the player: the ground is seen from an angle, so what is
# farther up is farther away. Within a pixel for all five explosives in a recording.
GROUND_X, GROUND_BEND, GROUND_Y, GROUND_FEET = .078, .00012, .119, 72
ANCHORS = 60                # explosives this far apart tell the party where the others are

_ICON = read_picture(Path(__file__).parent / "assets" / "remnant.png")
_MENU = read_picture(Path(__file__).parent / "assets" / "paused.png", cv2.IMREAD_GRAYSCALE)
# "Resume Game", "Options" and "Exit to Log In Screen": the mouse can light up or cover one of them.
_WORDS = [_MENU[2:18, 34:126], _MENU[37:51, 48:112], _MENU[96:112, 12:148]]
MENU_SCORE = .75            # the words score .9 and up in the game's menu, and below .5 without it
_ROUND = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))


def view(width, height):
    """(left, top, right, bottom) of the part of a game screen that is looked at."""
    s = height / HEIGHT
    x, y = width / 2, height * PLAYER
    return round(x - LEFT * s), round(y - UP * s), round(x + RIGHT * s), round(y + DOWN * s)


def shrink(part):
    """A screenshot of `view` at the size used here."""
    return cv2.resize(part, (WIDE, HIGH), interpolation=cv2.INTER_AREA if len(part) > HIGH else cv2.INTER_LINEAR)


def paused(image):
    """Is the game's own menu open over the map? `image` is made by `shrink`. Only knows it in English."""
    part = cv2.cvtColor(image[80:340, LEFT - 90:LEFT + 91], cv2.COLOR_BGR2GRAY)
    return any(cv2.matchTemplate(part, word, cv2.TM_CCOEFF_NORMED).max() >= MENU_SCORE for word in _WORDS)


def lines(image, covered=()):
    """(what is thin and lighter than its surroundings, places to ignore).

    The first is a picture of four layers: blue, green, red, and how blue it is. `covered` are rectangles
    where something else is drawn over the game.
    """
    thin = cv2.morphologyEx(image, cv2.MORPH_TOPHAT, _ROUND)
    light = cv2.addWeighted(image[:, :, 0], .75, image[:, :, 1], .25, 0)
    light = cv2.morphologyEx(light, cv2.MORPH_TOPHAT, _ROUND)
    blue = cv2.min(cv2.subtract(light, thin[:, :, 2]), 40)      # the ground is brown, the map's lines are not
    seen = cv2.merge([*cv2.split(thin), blue]).astype(np.float32)
    ignore = []
    for left, top, right, bottom in (HEALTH_BAR, PLAYER_MARK, *covered):
        # A little more than the place itself, as its edge looks like a line too.
        ignore.append((slice(max(0, int(top) - 3), max(0, int(bottom) + 4)),
                       slice(max(0, int(left) - 3), max(0, int(right) + 4))))
        seen[ignore[-1]] = 0
    return seen, ignore


def _alike(picture, part):
    """How well `part` fits at every place of `picture`, 1.0 at best.

    OpenCV's own scaled scores can't be used: they are random where the picture is empty, and an area
    has large empty parts. Here a place needs at least a quarter of the part's contrast to score.
    """
    h, w = part.shape
    sums, squares = (i[h:, w:] - i[:-h, w:] - i[h:, :-w] + i[:-h, :-w] for i in cv2.integral2(picture)[:2])
    there = squares - sums * sums / part.size
    here = float(part.var()) * part.size
    if not here:
        return np.zeros(there.shape, np.float32)
    return (cv2.matchTemplate(picture, part, cv2.TM_CCOEFF) / np.sqrt(here * np.maximum(there, here / 4))
            ).astype(np.float32)


def _best(picture, part):
    """(score, lead over the second best place, x, y) of `part` in `picture`, more exact than a pixel."""
    c = _alike(picture, part)
    _, score, _, (x, y) = cv2.minMaxLoc(c)

    def between(a, b, d):
        q = a - 2 * b + d
        return .5 * (a - d) / q if q else 0

    dx = between(*c[y, x - 1:x + 2]) if 0 < x < c.shape[1] - 1 else 0
    dy = between(*c[y - 1:y + 2, x]) if 0 < y < c.shape[0] - 1 else 0
    c[max(0, y - 5):y + 6, max(0, x - 5):x + 6] = -1
    return score, score - float(c.max()), x + float(dx), y + float(dy)


class Area:
    """The picture of one area. Places in it are measured from where the first screenshot had its corner."""

    def __init__(self, seen, ignore):
        self.pad = np.array([300, 300])         # from the picture's corner to the first screenshot's
        self.sum = np.zeros((HIGH + 600, WIDE + 600, 4), np.float32)
        self.count = np.zeros(self.sum.shape[:2], np.float32)
        self.at = np.zeros(2)       # where the screen's corner is now
        self.last = None            # and where it was when something was added
        self.steps, self.path = 0, 0.0
        self.number = secrets.randbelow(2 ** 40)        # no other area has it, also of another player
        self.spots = {}             # id: place
        self.sizes = {}             # id: this map's zoom against that of the player who sent the spot
        self.tried = {}             # (id, size): how much of the area was known then
        self._walls = 0, None
        self._proven = False
        self.add(seen, ignore)

    @property
    def proven(self):
        self._proven = self._proven or self.path >= PROVEN and self.steps >= 8 and cv2.countNonZero(self.walls()) >= SPOT_LINES
        return self._proven

    def add(self, seen, ignore):
        """Averages the screenshot in. The map stays, and the ground, which moves much faster, fades away."""
        if self.last is not None:
            step = np.hypot(*(self.at - self.last))
            if step < MOVED:
                return
            self.path += step
        self.last = self.at.copy()
        self._grow()
        corner = self.at + self.pad
        x, y = np.floor(corner).astype(int)
        move = np.float32([[1, 0, corner[0] - x], [0, 1, corner[1] - y]])
        seen = cv2.warpAffine(seen, move, (WIDE, HIGH))
        total, count = self.sum[y:y + HIGH, x:x + WIDE], self.count[y:y + HIGH, x:x + WIDE]
        kept = [(place, total[place].copy(), count[place].copy()) for place in ignore]
        cv2.min(count + 1, STEPS, dst=count)
        total += (seen - total) / count[:, :, None]
        for place, old, times in kept:
            total[place], count[place] = old, times
        self.steps += 1

    def _grow(self):
        corner = np.floor(self.at + self.pad).astype(int)
        size = np.array(self.count.shape[::-1])
        before = np.where(corner < 100, 400, 0)
        after = np.where(corner + (WIDE, HIGH) > size - 100, 400, 0)
        if before.any() or after.any():
            sides = ((before[1], after[1]), (before[0], after[0]))
            self.sum = np.pad(self.sum, (*sides, (0, 0)))
            self.count = np.pad(self.count, sides)
            self.pad = self.pad + before

    def follow(self, seen, reach):
        """Finds the screen in the area, at most `reach` from where it was. Returns whether it did."""
        edge = reach + 2
        part = seen[edge:HIGH - edge, edge:WIDE - edge, 3]
        x, y = np.round(self.at + self.pad).astype(int)
        around = self.sum[max(0, y):y + HIGH, max(0, x):x + WIDE, 3]
        if x < 0 or y < 0 or around.shape != (HIGH, WIDE):
            return False
        score, lead, px, py = _best(np.ascontiguousarray(around), np.ascontiguousarray(part))
        if score < SCORE or lead < LEAD:
            return False
        self.at = np.array([x + px - edge, y + py - edge]) - self.pad
        return True

    def search(self, seen):
        """Finds the screen anywhere in the area."""
        part = cv2.resize(seen[CORE:-CORE, CORE:-CORE, 3], None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
        whole = cv2.resize(self.sum[:, :, 3], None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
        score, lead, x, y = _best(whole, part)
        if score < LOST_SCORE or lead < LOST_LEAD:
            return False
        before, self.at = self.at, np.array([2 * x - CORE, 2 * y - CORE]) - self.pad
        if self.follow(seen, 6):
            self.last = self.at.copy()
            return True
        self.at = before
        return False

    def walls(self):
        """The walls as a black and white picture, 1 where there is one.

        Leaves out what other players may see differently: the light blue edge of what was explored,
        icons, dots and names.
        """
        if self._walls[0] == self.steps:
            return self._walls[1]
        blue, green, red = (self.sum[:, :, i] for i in range(3))
        # The edge of what was explored is as blue and green as a wall, but has much less red.
        wall = ((blue - cv2.blur(blue, (25, 25)) > 6) & (blue > red + .7) & (green - red < .22 * blue)
                & (self.count >= 8))
        n, labels, boxes, _ = cv2.connectedComponentsWithStats(wall.astype(np.uint8), connectivity=8)
        keep = np.zeros(n, np.uint8)
        for i in range(1, n):
            w, h = boxes[i, cv2.CC_STAT_WIDTH], boxes[i, cv2.CC_STAT_HEIGHT]
            keep[i] = max(w, h) >= 22 and min(w, h) >= 12
        self._walls = self.steps, keep[labels]
        return self._walls[1]

    def spot(self, place):
        """The walls around a place as text, or None while too few are known."""
        x, y = np.round(place + self.pad).astype(int)
        walls = np.pad(self.walls(), REACH)
        around = walls[y:y + 2 * REACH + 1, x:x + 2 * REACH + 1]
        for reach in range(REACH, 50, -10):
            cut = REACH - reach
            part = around[cut:2 * REACH + 1 - cut, cut:2 * REACH + 1 - cut]
            if cv2.countNonZero(part) < SPOT_LINES:
                return None
            text = base64.b64encode(zlib.compress(np.packbits(part).tobytes(), 9)).decode()
            if len(text) <= SPOT_LONGEST:
                return text
        return None

    def find(self, spot, size):
        """(score, place) of another map's spot in this area, or None. `size` is this map's zoom against the other's."""
        walls = cv2.GaussianBlur(self.walls() * np.float32(255), (0, 0), 1.5)
        part = cv2.GaussianBlur(cv2.resize(spot, None, fx=size, fy=size, interpolation=cv2.INTER_LINEAR), (0, 0), 1.5)
        if min(walls.shape) < part.shape[0]:
            return None
        score, lead, x, y = _best(walls, part)
        if score < SPOT_SCORE or lead < SPOT_LEAD:
            return None
        return score, np.array([x, y]) + (part.shape[0] - 1) / 2 - self.pad


def read_spot(text):
    """The picture in a spot, or None if it isn't one. It can come from someone else's computer."""
    try:
        reader = zlib.decompressobj()
        data = reader.decompress(base64.b64decode(text, validate=True), 10_000)
        side = next(s for s in range(2 * REACH + 1, 100, -20) if len(data) == (s * s + 7) // 8)
    except (ValueError, TypeError, zlib.error, StopIteration):
        return None
    return np.unpackbits(np.frombuffer(data, np.uint8))[:side * side].reshape(side, side) * np.float32(255)


def nearest_icon(image):
    """Where on the screen's part the remnant icon nearest to the player is, or None."""
    reach = NEAR + 8
    part = image[UP - reach:UP + reach + 1, LEFT - reach:LEFT + reach + 1]
    c = cv2.matchTemplate(part, _ICON, cv2.TM_CCOEFF_NORMED)
    half = (_ICON.shape[0] - 1) / 2
    found = [(np.hypot(x + half - reach, y + half - reach), x + half - reach, y + half - reach)
             for y, x in np.argwhere(c >= ICON_SCORE) if c[y, x] == c[max(0, y - 4):y + 5, max(0, x - 4):x + 5].max()]
    distance, x, y = min(found, default=(NEAR + 1, 0, 0))
    return HERE + (x, y) if distance <= NEAR else None


def blast_id(blast):
    """What `spots` calls the spot of an explosive."""
    return blast.get("spot") and "explosive " + blast["spot"]


class Follower:
    """Knows which area the player is in, and where the picked remnants are on the screen."""

    def __init__(self):
        self.areas = []
        self.area = None            # the one on the screen now, else None
        self.new = None             # one that isn't trusted yet
        self.lost = 0.0             # since when the map isn't found
        self.searched = 0.0
        self.last = 0.0
        self.here = None            # (area, place, whether that is an icon, when) of the player
        self.jumped = -99.0         # when the map was last found somewhere else than expected
        self.opened = None          # when the panel was opened
        self.sizes = list(SIZES)
        self.before = None          # (area, where it was, when) of the last look

    def see(self, image, now, covered=(), still=False):
        """Follows the map to the next screenshot, made by `shrink`. Returns whether it is there.

        `still` while a panel is open: the player stands still then, and a map that jumps was moved
        aside by the panel, which would put a pick in the wrong place.
        """
        if still != (self.opened is not None):
            self.opened = now if still else None
        seen, ignore = lines(image, covered)
        reach = int(min(12 + 40 * (now - self.last), 40))
        self.last = now
        area = self.area or self.new
        if area and area.follow(seen, reach):
            area.add(seen, ignore)
        elif still:
            return False
        elif self.area:
            self.areas.sort(key=lambda a: a is self.area)       # the latest is searched first
            self.area, self.lost = None, now
            return False
        else:
            self.new = Area(seen, ignore)
        if not self.area:
            if self.areas and now - self.searched > .4:
                self.searched = now
                for area in reversed(self.areas):
                    before = area.at
                    if area.search(seen):
                        if np.hypot(*(area.at - before)) > 60:
                            self.jumped = now
                        self.area, self.new = area, None
                        break
            if self.new and self.new.proven:
                self.area, self.new = self.new, None
                self.areas = [*self.areas, self.area][-AREAS:]
        self._stand(image, now)
        area = self.area or self.new
        self.before = area, area.at.copy(), now
        return self.area is not None

    def aim(self, x, y):
        """The explosive that a click on the ground may place, or None while the map isn't there.

        x is from the middle of a 720 high screen and y from its top.
        """
        if not self.before or self.last - self.before[2] > .5:
            return None
        area, at, _ = self.before
        y -= PLAYER * HEIGHT
        place = at + HERE + (x * (GROUND_X - GROUND_BEND * y), GROUND_Y * (y + GROUND_FEET))
        return {"area": area.number, "at": [round(float(v), 1) for v in place]}

    def _stand(self, image, now):
        area = self.area or self.new
        place, icon = area.at + HERE, nearest_icon(image)
        if icon is None and now - self.jumped < 10:
            return          # a panel that wasn't noticed yet may have moved the map aside
        if icon is not None:
            self.here = area, area.at + icon, True, now
        elif not (self.here and self.here[0] is area and self.here[2] and np.hypot(*(self.here[1] - place)) <= NEAR):
            self.here = area, place, False, now     # else the icon that was near is still near, only covered

    def pick(self, id, now):
        """The player picked in the remnant beside them. Without a recent place there is no mark."""
        areas = [a for a in (*self.areas, self.new) if a]
        if any(id in a.spots for a in areas) or not self.here:
            return
        area, place, icon, when = self.here
        if (self.opened or now) - when > 10 or not any(a is area for a in areas):
            return
        if not icon:        # someone's mark can cover it
            near = min(area.spots.values(), key=lambda p: np.hypot(*(p - place)), default=None)
            if near is not None and np.hypot(*(near - place)) <= NEAR:
                place = near
        area.spots[id] = place

    def elsewhere(self, now):
        """Ids of picks that are surely in another remnant than the one beside the player."""
        here, area, opened = self.here, self.area, self.opened      # they change on another thread
        if not here or here[0] is not area or (opened or now) - here[3] > 10:
            return set()
        # Either place can be that of the player instead of the remnant's own.
        return {id for id, place in list(area.spots.items()) if np.hypot(*(place - here[1])) > 2 * NEAR}

    def blasts(self, blasts):
        """Where explosives are on the screen's part. Of another player's, those near a spot that was found."""
        area = self.area
        if not area:
            return [None] * len(blasts)
        anchors = [(b, area.spots[id], area.sizes.get(id, 1)) for b in blasts
                   if b and (id := blast_id(b)) and id in area.spots]
        places = []
        for b in blasts:
            place = None
            if b and b["area"] == area.number:
                place = np.array(b["at"], float)
            elif b:
                near = min((a for a in anchors if a[0]["area"] == b["area"]), default=None,
                           key=lambda a: np.hypot(a[0]["at"][0] - b["at"][0], a[0]["at"][1] - b["at"][1]))
                if near:
                    place = near[1] + (np.array(b["at"], float) - near[0]["at"]) * near[2]
            places.append(None if place is None else tuple(place - area.at))
        return places

    def blast_spot(self, blasts, i):
        """The spot of explosive `i` as text, if the party needs it: one for all that are close together."""
        b = blasts[i]
        if not b or any(o and o.get("spot") and o["area"] == b["area"]
                        and np.hypot(o["at"][0] - b["at"][0], o["at"][1] - b["at"][1]) < ANCHORS for o in blasts):
            return None
        for area in [*self.areas, self.new]:
            if area and area.number == b["area"] and area.proven:
                return area.spot(np.array(b["at"], float))

    def spot(self, id):
        """The spot of a pick made here as text, once enough of the walls is known."""
        for area in [*self.areas, self.new]:
            if area and id in area.spots and area.proven:
                return area.spot(area.spots[id])

    def look_for(self, spots):
        """Tries to find one of `spots`, {id: text}, in this area. A try takes a while, so only one at a time."""
        area = self.area
        for size in self.sizes if area else ():
            for id, text in spots.items():
                if id in area.spots or area.steps < area.tried.get((id, size), -STEPS) + STEPS:
                    continue
                area.tried[id, size] = area.steps
                spot = read_spot(text)
                found = area.find(spot, size) if spot is not None else None
                if found:
                    if size != 1:       # the next size can fit even better
                        near = [(found, size)] + [(area.find(spot, s), s) for s in (size * SIZE_STEP, size / SIZE_STEP)]
                        found, size = max((f for f in near if f[0]), key=lambda f: f[0][0])
                    area.spots[id], area.sizes[id] = found[1], size
                    self.sizes.sort(key=lambda s: abs(s / size - 1) > .01)    # the others' marks are likely at the same zoom
                return

    def forget(self, ids):
        """Keeps only the marks of picks that are still in the list."""
        for area in [*self.areas, self.new]:
            if area:
                area.spots = {id: place for id, place in area.spots.items() if id in ids}

    def marks(self):
        """{id: (x, y)} on the screen's part."""
        return {id: place - self.area.at for id, place in self.area.spots.items()} if self.area else {}

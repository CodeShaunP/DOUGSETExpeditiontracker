"""Turns clicks on panel rows into the list of runes carried forward."""
import json
import re
import secrets
import threading
import time
from collections import Counter
from pathlib import Path

from detector import PITCH, SAME_RUNE, Detector, same_picture, same_row, similarity
from pictures import read_picture, save_picture
from reader import read_line
from runelist import GROUPS, WARN, listed

REOPEN_SECONDS = 60    # this soon after a choice, half of a Remnant's rows are enough to know it again
CLOSED_SECONDS = 1.0
NAMED = 0.6            # enough for a name: read small or off-center, the right one scores 0.69 and up, others 0.48 at most
KNOWN = Path(__file__).parent / "assets" / "runes"     # one picture per rune, named after it


def load_known(folder=KNOWN):
    return {p.stem: read_picture(p) for p in sorted(Path(folder).glob("*.png"))}


def whole(loot):
    """Was the line read from its start, "3x Regal Orb"? A rune's tooltip can cover the start."""
    return bool(re.match(r"\d+\s*[x×]\s*\S", loot or "", re.IGNORECASE))


def closest(runes, image, alike=SAME_RUNE):
    """Key of the picture in `runes` that shows the same rune, or None."""
    best = max(runes, key=lambda k: similarity(runes[k], image), default=None)
    return best if best and similarity(runes[best], image) >= alike else None


def _row_alike(a, b):
    """`a` and `b` are the names of a row's runes, "" for one that wasn't recognized."""
    if len(a) != len(b):
        return False
    known = [(m, n) for m, n in zip(a, b) if m and n]
    return len(known) * 2 > len(a) and all(m == n for m, n in known)


def same_remnant(a, b, part=False):
    """Do two choices belong to the same Remnant, going by its runes? The relay has the same rule.

    A tooltip can hide a rune or a row, so most rows have to be the same, not all. With `part` it is
    enough that one of them shows at least half of the other's rows and nothing else.
    """
    rows, others = a.get("remnant") or [], list(b.get("remnant") or [])
    if not rows or not others:
        return False
    # Two Remnants can offer the same combinations and carry another slot. Hidden spikes say nothing.
    slots, other_slots = set(a.get("slots") or ()), set(b.get("slots") or ())
    if not (slots <= other_slots or other_slots <= slots):
        return False
    fewest, most, same = min(len(rows), len(others)), max(len(rows), len(others)), 0
    for row in rows:
        at = next((i for i, other in enumerate(others) if _row_alike(row, other)), None)
        if at is not None:
            del others[at]
            same += 1
    return same / most >= .75 or part and same == fewest and same / most >= .5


class Tracker:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.images = self.folder / "runes"
        self.images.mkdir(parents=True, exist_ok=True)
        self.detector = Detector()
        self.lock = threading.RLock()
        self.rows = []
        self._full = []              # the most that was seen of the open panel; a tooltip can hide rows later
        self.changed = True
        self._panel = 0              # counts panel openings
        self._last_seen = 0.0
        self._last_click = None      # (panel number, time, the choice's id)
        self.share = lambda kind, choice=None, **more: None      # party mode listens here for changes
        self.warn, self.party_warn = set(WARN), set()       # runes to warn about: chosen here, and by a party's host
        self.arrived = []            # lists of such runes in picks that others in the party just made
        self.blasts, self.fired = [], False         # explosives in the order they were placed, and whether they went off
        self.party_blasts = None     # (blasts, fired) of the party's host while in someone else's party
        self._explosives = None      # how many there were before the first was placed
        self.names, self.choices = {}, []
        state = self.folder / "state.json"
        if state.exists():
            try:
                data = json.loads(state.read_text("utf-8"))
                self.names, self.choices = data["names"], data["choices"]
                self.blasts, self.fired = data.get("blasts", []), data.get("fired", False)
            except (ValueError, KeyError):
                state.replace(state.with_suffix(".broken.json"))
        for choice in self.choices:         # saved before choices had one
            choice.setdefault("id", secrets.token_hex(8))
        self.runes = {p.stem: read_picture(p) for p in self.images.glob("rune*.png")}
        self.known = load_known()
        self._recognized = {k: closest(self.known, v, NAMED) for k, v in self.runes.items()}

    def scan(self, frame, now=None):
        now = time.monotonic() if now is None else now
        rows = self.detector.scan(frame, self.rows)
        with self.lock:
            for row in rows:        # what was read before is still true for an unchanged row
                old = next((o for o in self.rows if abs(o.y - row.y) <= 6 and same_row(o, row)), None)
                if old and not row.read:
                    row.loot, row.clear = old.loot, old.clear
                    row.read = old.read and same_picture(old.reward, row.reward)
            if rows:
                if not self._last_seen or now - self._last_seen > CLOSED_SECONDS:
                    self._panel += 1
                    self._full = []
                self._last_seen = now
                hidden = len(rows) < len(self._full) and all(any(same_row(r, f) for f in self._full) for r in rows)
                if not hidden:
                    self._full = rows
            self.rows = rows

    def click(self, x, y, now=None, elsewhere=()):
        """A left click at frame pixel x, y. Returns the choice it made, if any.

        `elsewhere` has the ids of choices that the map shows at another place than the player's.
        """
        now = time.monotonic() if now is None else now
        with self.lock:
            nx, ny = x * self.detector.scale, y * self.detector.scale
            row = next((r for r in self.rows if r.contains(nx, ny)), None)
            if row is None:
                return None
            left = min(r.x for r in self._full)
            choice = {"carried": [self._identify(i) for i in row.carried],
                      "reward": self._save_reward(row.reward if row.clear is None else row.clear),
                      "runes": [closest(self.known, t.image, NAMED) or "" for t in row.tiles],
                      # Tells party members' picks in the same remnant apart from picks in another.
                      "remnant": [[closest(self.known, t.image, NAMED) or "" for t in r.tiles] for r in self._full],
                      "slots": sorted({round((r.x - left) / PITCH) + i
                                       for r in self._full for i, t in enumerate(r.tiles) if t.carried})}
            choice["id"] = self._changes(choice, now, elsewhere) or secrets.token_hex(8)
            if elsewhere:
                choice["elsewhere"] = sorted(elsewhere)
            if whole(row.loot):         # read already, maybe before a tooltip covered part of it
                choice["loot"] = row.loot
            old = next((i for i, c in enumerate(self.choices) if c["id"] == choice["id"]), None)
            if old is None:
                self.choices.append(choice)
            else:
                if self.choices[old].get("spot"):       # it is still the same remnant
                    choice["spot"] = self.choices[old]["spot"]
                self._forget(self.choices[old])
                self.choices[old] = choice
            self._last_click = (self._panel, now, choice["id"])
            self._save()
            self.share("pick", choice)
            return choice

    @property
    def panel_seen(self):
        """When the panel was last on the screen."""
        return self._last_seen

    def set_spot(self, id, spot):
        """Remembers where on the map a choice was made, see gamemap.py."""
        with self.lock:
            choice = next((c for c in self.choices if c["id"] == id), None)
            if choice and not choice.get("spot"):
                choice["spot"] = spot
                self._save()
                self.share("update", choice)

    def read_loot(self):
        """Reads the loot names that are still only pictures. Slow, so not done in click()."""
        with self.lock:
            rows = [r for r in self.rows if not r.read]
        for row in rows:
            loot = read_line(row.reward)
            with self.lock:
                if whole(loot) or not whole(row.loot):
                    row.loot = loot
                    row.clear = row.reward if whole(loot) else None
                row.read = True
        with self.lock:
            todo = [c for c in self.choices if "loot" not in c and c["reward"]]
        for choice in todo:
            image = read_picture(self.folder / choice["reward"])
            loot = "" if image is None else read_line(image)
            with self.lock:
                choice["loot"] = loot
                self._save()
                if any(c is choice for c in self.choices):      # not changed or removed meanwhile
                    self.share("update", choice)

    def _changes(self, choice, now, elsewhere):
        """The id of the choice that this one replaces, made in the same Remnant, or None."""
        panel, when, last = self._last_click or (None, 0, None)
        if panel == self._panel:
            return last
        for old in reversed(self.choices):
            recent = old["id"] == last and now - when < REOPEN_SECONDS
            if old["id"] not in elsewhere and same_remnant(old, choice, part=recent):
                return old["id"]
        return None

    def _identify(self, image):
        best = closest(self.runes, image)
        if best:
            if not self._recognized.get(best):      # saved from a poor picture, this one may be better
                self._recognized[best] = closest(self.known, image, NAMED)
            return best
        rune = f"rune{max((int(k[4:]) for k in self.runes), default=0) + 1:03d}"
        self.runes[rune] = image
        self._recognized[rune] = closest(self.known, image, NAMED)
        save_picture(self.images / f"{rune}.png", image)
        return rune

    def _save_reward(self, image):
        name = f"reward{time.time_ns()}.png"
        save_picture(self.folder / name, image)
        return name

    def _forget(self, choice):
        """Deletes the picture of a choice that leaves the list."""
        if choice["reward"]:
            (self.folder / choice["reward"]).unlink(missing_ok=True)

    def remove(self, id):
        with self.lock:
            for choice in [c for c in self.choices if c["id"] == id]:
                self._forget(choice)
                self.choices.remove(choice)
                self._save()
                self.share("remove", id=id)

    def reset(self):
        with self.lock:
            self.blasts, self.fired, self._explosives = [], False, None
            gone = [c["id"] for c in self.choices]
            self.replace([])
            if gone:
                self.share("clear", ids=gone)

    def replace(self, choices):
        """Shows another list in place of this one."""
        with self.lock:
            for choice in self.choices:
                self._forget(choice)
            self.choices = choices
            self._last_click = None
            self._save()

    def explosives_left(self, left, some, aims):
        """What the game says: so many explosives are left, and whether the last one can be taken back.

        `aims` are what the last clicks may have placed, None where the map wasn't there. Returns whether one more
        was placed. One with an unknown place is None in `blasts`, so that the others keep their numbers.
        """
        with self.lock:
            before, placed = (list(self.blasts), self.fired), len(self.blasts)
            if self._explosives is None:
                self._explosives = left + placed
            used = self._explosives - left
            if not some and placed and (used == placed or used > placed and not self.fired):
                self.fired = True       # none can be taken back, though some are gone
            elif not some or self.fired:        # all were taken back, or a new expedition
                self.blasts, self.fired, self._explosives = [], False, left
                used = 0
            elif used < 0:
                used, self._explosives = placed, left + placed
            new = max(0, used - len(self.blasts))
            aims = aims[-new:] if new else []
            self.blasts = self.blasts[:used] + [None] * (new - len(aims)) + aims
            if before != (self.blasts, self.fired):
                self._save()
            return new > 0

    def explosives(self):
        """(explosives, whether they went off): the host's in a party, else those placed here."""
        with self.lock:
            blasts, fired = (self.blasts, self.fired) if self.party_blasts is None else self.party_blasts
            return list(blasts), fired

    def set_blast_spot(self, blast, spot):
        with self.lock:
            if any(b is blast for b in self.blasts):
                blast["spot"] = spot
                self._save()

    def put_aside(self):
        """Empties the list and returns what was in it, to `replace` it with later."""
        with self.lock:
            choices, self.choices = self.choices, []
            self._last_click = None
            self._save()
            return choices

    def show(self, picks, first=False):
        """Shows a party's list: {"id", "carried": rune names, "runes", "loot", "spot"}.

        Choices made here keep their pictures. With `first`, the list was there before this tracker joined.
        """
        with self.lock:
            before = {c["id"]: self.unwanted(c) for c in self.choices}
            mine = {c["id"]: c for c in self.choices if c["reward"]}
            choices = [mine.pop(p["id"], None) or {**p, "carried": ["=" + (n or "") for n in p["carried"]],
                                                   "reward": None} for p in picks]
            for choice, pick in zip(choices, picks):    # someone who picked there before knew the place
                if pick.get("spot") and not choice.get("spot"):
                    choice["spot"] = pick["spot"]
                    self.changed = True
            for choice in mine.values():
                self._forget(choice)
            for choice in choices:
                new = set(self.unwanted(choice)) - set(before.get(choice["id"], ()))
                if new and not choice["reward"] and not first:
                    self.arrived.append(sorted(new))
            if choices != self.choices:
                self.choices = choices
                self._save()

    def name(self, rune):
        """The name typed for a rune, else the one it is recognized by, else None.

        A rune from another party member is "=" and its name there, as its picture is not sent.
        """
        if rune.startswith("="):
            return rune[1:] or None
        return self.names.get(rune) or self._recognized.get(rune)

    def unwanted(self, choice):
        """Names of the runes to warn about in a choice, carried or not.

        Of a party member with version 1.8 or older only the carried runes are known.
        """
        names = [*choice.get("runes", ()), *(self.name(rune) or "" for rune in choice["carried"])]
        return sorted((self.warn | self.party_warn) & {listed(n) for n in names})

    def need_have(self):
        """What the need/have table shows: (groups, unnamed).

        Each group is a list of (rune name, times carried in this expedition). A last
        group holds carried runes with a name that isn't in the list. `unnamed` counts
        the carried runes that have no name yet.
        """
        with self.lock:
            names = [self.name(rune) for choice in self.choices for rune in choice["carried"]]
        have = Counter(listed(n) for n in names if n)
        groups = [[(name, have.pop(name, 0)) for name in group] for group in GROUPS]
        return groups + [sorted(have.items())], names.count(None)

    def rename(self, rune, name):
        with self.lock:
            self.names[rune] = name.strip()
            self._save()
            for choice in self.choices:
                if rune in choice["carried"]:
                    self.share("update", choice)

    def _save(self):
        temp = self.folder / "state.tmp"
        temp.write_text(json.dumps({"names": self.names, "choices": self.choices,
                                    "blasts": self.blasts, "fired": self.fired}, indent=1), "utf-8")
        temp.replace(self.folder / "state.json")
        self.changed = True

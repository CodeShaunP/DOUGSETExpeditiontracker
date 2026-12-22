"""Turns clicks on panel rows into the list of runes carried forward."""
import json
import re
import secrets
import threading
import time
from collections import Counter
from pathlib import Path

from detector import SAME_RUNE, Detector, same_picture, same_row, similarity
from pictures import read_picture, save_picture
from reader import read_line
from runelist import GROUPS, listed

REOPEN_SECONDS = 60    # reopening the same Remnant within this time changes the choice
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


class Tracker:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.images = self.folder / "runes"
        self.images.mkdir(parents=True, exist_ok=True)
        self.detector = Detector()
        self.lock = threading.RLock()
        self.rows = []
        self.changed = True
        self._panel = 0              # counts panel openings
        self._last_seen = 0.0
        self._last_click = None      # (panel number, rows, time, the choice's id)
        self.share = lambda kind, choice=None, **more: None      # party mode listens here for changes
        self.names, self.choices = {}, []
        state = self.folder / "state.json"
        if state.exists():
            try:
                data = json.loads(state.read_text("utf-8"))
                self.names, self.choices = data["names"], data["choices"]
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
                    row.loot, row.read = old.loot, old.read and same_picture(old.reward, row.reward)
            if rows:
                if not self._last_seen or now - self._last_seen > CLOSED_SECONDS:
                    self._panel += 1
                self._last_seen = now
            self.rows = rows

    def click(self, x, y, now=None):
        """A left click at frame pixel x, y. Returns the choice it made, if any."""
        now = time.monotonic() if now is None else now
        with self.lock:
            nx, ny = x * self.detector.scale, y * self.detector.scale
            row = next((r for r in self.rows if r.contains(nx, ny)), None)
            if row is None:
                return None
            choice = {"id": self._last_click[3] if self._changes_last(now) else secrets.token_hex(8),
                      "carried": [self._identify(i) for i in row.carried],
                      "reward": self._save_reward(row.reward),
                      # Tells party members' picks in the same remnant apart from picks in another.
                      "remnant": [[closest(self.known, t.image, NAMED) or "" for t in r.tiles] for r in self.rows]}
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
            self._last_click = (self._panel, self.rows, now, choice["id"])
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

    def _changes_last(self, now):
        if not self._last_click:
            return False
        panel, rows, when, _ = self._last_click
        if panel == self._panel:
            return True
        return (now - when < REOPEN_SECONDS and len(rows) == len(self.rows)
                and all(same_row(a, b) for a, b in zip(rows, self.rows)))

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

    def put_aside(self):
        """Empties the list and returns what was in it, to `replace` it with later."""
        with self.lock:
            choices, self.choices = self.choices, []
            self._last_click = None
            self._save()
            return choices

    def show(self, picks):
        """Shows a party's list: {"id", "carried": rune names, "loot", "spot"}. Choices made here keep their pictures."""
        with self.lock:
            mine = {c["id"]: c for c in self.choices if c["reward"]}
            choices = [mine.pop(p["id"], None) or {**p, "carried": ["=" + (n or "") for n in p["carried"]],
                                                   "reward": None} for p in picks]
            for choice, pick in zip(choices, picks):    # someone who picked there before knew the place
                if pick.get("spot") and not choice.get("spot"):
                    choice["spot"] = pick["spot"]
                    self.changed = True
            for choice in mine.values():
                self._forget(choice)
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
        temp.write_text(json.dumps({"names": self.names, "choices": self.choices}, indent=1), "utf-8")
        temp.replace(self.folder / "state.json")
        self.changed = True

"""Turns clicks on panel rows into the list of runes carried forward."""
import json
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
KNOWN = Path(__file__).parent / "assets" / "runes"     # one picture per rune, named after it


def load_known(folder=KNOWN):
    return {p.stem: read_picture(p) for p in sorted(Path(folder).glob("*.png"))}


def closest(runes, image):
    """Key of the picture in `runes` that shows the same rune, or None."""
    best = max(runes, key=lambda k: similarity(runes[k], image), default=None)
    return best if best and similarity(runes[best], image) >= SAME_RUNE else None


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
        self._last_click = None      # (panel number, rows, time)
        self.names, self.choices = {}, []
        state = self.folder / "state.json"
        if state.exists():
            try:
                data = json.loads(state.read_text("utf-8"))
                self.names, self.choices = data["names"], data["choices"]
            except (ValueError, KeyError):
                state.replace(state.with_suffix(".broken.json"))
        self.runes = {p.stem: read_picture(p) for p in self.images.glob("rune*.png")}
        self.known = load_known()
        self._recognized = {k: closest(self.known, v) for k, v in self.runes.items()}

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
            choice = {"carried": [self._identify(i) for i in row.carried],
                      "reward": self._save_reward(row.reward)}
            if self._changes_last(now) and self.choices:
                self._drop(len(self.choices) - 1)
            self.choices.append(choice)
            self._last_click = (self._panel, self.rows, now)
            self._save()
            return choice

    def read_loot(self):
        """Reads the loot names that are still only pictures. Slow, so not done in click()."""
        with self.lock:
            rows = [r for r in self.rows if not r.read]
        for row in rows:
            loot = read_line(row.reward)
            with self.lock:
                row.loot, row.read = loot, True
        with self.lock:
            todo = [c for c in self.choices if "loot" not in c]
        for choice in todo:
            image = read_picture(self.folder / choice["reward"])
            loot = "" if image is None else read_line(image)
            with self.lock:
                choice["loot"] = loot
                self._save()

    def _changes_last(self, now):
        if not self._last_click:
            return False
        panel, rows, when = self._last_click
        if panel == self._panel:
            return True
        return (now - when < REOPEN_SECONDS and len(rows) == len(self.rows)
                and all(same_row(a, b) for a, b in zip(rows, self.rows)))

    def _identify(self, image):
        best = closest(self.runes, image)
        if best:
            return best
        rune = f"rune{max((int(k[4:]) for k in self.runes), default=0) + 1:03d}"
        self.runes[rune] = image
        self._recognized[rune] = closest(self.known, image)
        save_picture(self.images / f"{rune}.png", image)
        return rune

    def _save_reward(self, image):
        name = f"reward{time.time_ns()}.png"
        save_picture(self.folder / name, image)
        return name

    def _drop(self, index):
        gone = self.choices.pop(index)
        (self.folder / gone["reward"]).unlink(missing_ok=True)

    def remove(self, index):
        with self.lock:
            if index == len(self.choices) - 1:
                self._last_click = None
            self._drop(index)
            self._save()

    def reset(self):
        with self.lock:
            while self.choices:
                self._drop(0)
            self._last_click = None
            self._save()

    def name(self, rune):
        """The name typed for a rune, else the one it is recognized by, else None."""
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

    def _save(self):
        temp = self.folder / "state.tmp"
        temp.write_text(json.dumps({"names": self.names, "choices": self.choices}, indent=1), "utf-8")
        temp.replace(self.folder / "state.json")
        self.changed = True

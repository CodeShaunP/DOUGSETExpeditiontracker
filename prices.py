"""Prices from poe.ninja for the loot in the list.

Uses only the economy endpoints described on https://poe.ninja/docs/api. They are free to use
but ask for restraint, so prices are kept on disk and fetched again at most once an hour.
"""
import json
import re
import time
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

import requests

API = "https://poe.ninja/poe2/api/economy/"
ICONS = "https://assets.poe.ninja/"
HEADERS = {"User-Agent": "expedition-loot-overlay/1.0"}
TYPES = ["Currency", "Runes", "Expedition", "Verisium", "Ritual", "Fragments", "Abyss", "UncutGems",
         "LineageSupportGems", "Essences", "SoulCores", "Idols", "Delirium", "Breach", "Forgemarks"]
DEFAULT_LEAGUE = "Conquerors of Wraeclast"
REFRESH_SECONDS = 3600       # poe.ninja's own PoE 2 prices change about once an hour
RETRY_SECONDS = 300          # after a failure; doubles each time, up to an hour
SAME_WORD = 0.76      # Bear and Boar score 0.75


class NoPrices(Exception):
    """poe.ninja answered, but has nothing for this league."""


@dataclass
class Worth:
    total: float
    count: int
    unit: str       # "div" or "ex"
    divine: float   # the total in each currency
    exalted: float

    @property
    def text(self):
        return _short(self.total)

    @property
    def each(self):
        return _short(self.total / self.count)


def split_count(text):
    """"3x Regal Orb" is (3, "Regal Orb"), also after the words of a tooltip that covers the line's start."""
    found = re.match(r"(?:.*\D)?(\d+)\s*[x×]\s*(.+)", text, re.IGNORECASE)
    return (int(found[1]), found[2].strip()) if found else (1, text.strip())


def _words(name):
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.findall(r"[a-z0-9]+", plain.replace("'", ""))


def find(name, names):
    """The entry of `names` that `name`, as read from the screen, stands for, or None.

    Allows for a misread letter, but a different word or number is a different item:
    "Greater Storm Rune" is not "Lesser Storm Rune", nor is level 18 level 16.
    """
    words = _words(name)
    best, best_score = None, 0
    for other in names:
        theirs = _words(other)
        if "".join(theirs) == "".join(words):       # also when a space was misread
            return other
        if len(theirs) != len(words):
            continue
        scores = [1 if a == b else 0 if a.isdigit() or b.isdigit() else SequenceMatcher(None, a, b).ratio()
                  for a, b in zip(words, theirs)]
        if scores and min(scores) >= SAME_WORD and sum(scores) > best_score:
            best, best_score = other, sum(scores)
    return best


def _short(value):
    if value >= 100:
        return f"{value:,.0f}"
    return f"{value:.1f}".removesuffix(".0") if value >= 1 else f"{value:.2g}" if value >= .01 else "<0.01"


def is_random(text):
    """"Unique Sword" can be any unique sword, so it has no price of its own."""
    return "unique" in _words(split_count(text)[1])


class Prices:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.settings = {"league": DEFAULT_LEAGUE, "on_screen": True, "on_map": True, "marks_shown": True,
                         "marks_key": [], "rumours": True, **self._load("settings.json")}
        cache = self._load("prices.json")
        self.leagues = cache.get("leagues") or [DEFAULT_LEAGUE]
        self._cache = cache.get("prices") or {}      # league: {"time", "types": {type: overview}}
        self.error = None
        self._failures, self._retry_at = 0, 0

    def _load(self, name):
        try:
            data = json.loads((self.folder / name).read_text("utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _store(self, name, data):
        temp = self.folder / (name + ".tmp")
        temp.write_text(json.dumps(data), "utf-8")
        temp.replace(self.folder / name)

    @property
    def league(self):
        return self.settings["league"]

    def choose(self, league):
        self.error, self._failures, self._retry_at = None, 0, 0
        self.set("league", league)

    def set(self, name, value):
        self.settings[name] = value
        self._store("settings.json", self.settings)

    def updated(self):
        """When the chosen league's prices were fetched, or None."""
        return self._cache.get(self.league, {}).get("time")

    def refresh(self, now=None):
        """Fetches prices if they are due. True if there is something new to show."""
        now = time.time() if now is None else now
        league, when = self.league, self.updated()
        if now < self._retry_at or (when and 0 <= now - when < REFRESH_SECONDS):
            return False
        try:
            self._fetch(league, now)
            error, wait = None, 0
        except NoPrices as e:
            error, wait = str(e), REFRESH_SECONDS
        except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError) as e:
            wait = min(RETRY_SECONDS * 2 ** self._failures, REFRESH_SECONDS)
            error = f"Can't get prices from poe.ninja ({type(e).__name__}), trying again in {wait // 60} min"
        if league == self.league:        # it can be changed while this runs
            self.error = error
            self._failures = self._failures + 1 if error else 0
            self._retry_at = now + wait
        return True

    def _fetch(self, league, now):
        old = self._cache.get(league, {}).get("types", {})
        with requests.Session() as session:
            session.headers.update(HEADERS)

            def get(path, **more):
                return session.get(API + path, timeout=15, **more)

            answer = get("leagues")
            answer.raise_for_status()
            self.leagues = [entry["id"] for entry in answer.json()]
            types = {}
            for kind in TYPES:
                known = old.get(kind, {})
                etag = known.get("etag") if "icons" in known else None
                answer = get("exchange/current/overview", params={"league": league, "type": kind},
                             headers={"If-None-Match": etag} if etag else {})
                if answer.status_code == 304:
                    types[kind] = old[kind]
                elif answer.status_code != 404:       # 404: nothing there for this league
                    answer.raise_for_status()
                    types[kind] = {**self._overview(answer.json()), "etag": answer.headers.get("ETag")}
        if not types:
            raise NoPrices(f"poe.ninja has no prices for {league}")
        self._cache[league] = {"time": now, "types": types}
        self._store("prices.json", {"leagues": self.leagues, "prices": self._cache})
        self._fetch_icons(types)

    def icon(self, unit):
        """File with the picture of a currency. It may not be there (yet)."""
        return self.folder / f"icon-{unit}.webp"

    def _fetch_icons(self, types):
        """Gets the two currency pictures, once. Prices work without them."""
        urls = next((t["icons"] for t in types.values() if t.get("icons")), {})
        for unit, currency in (("div", "divine"), ("ex", "exalted")):
            url = urls.get(currency) or ""
            if self.icon(unit).exists() or not url.startswith(ICONS):
                continue
            try:
                answer = requests.get(url, headers=HEADERS, timeout=15)
                answer.raise_for_status()
                self.icon(unit).write_bytes(answer.content)
            except (requests.RequestException, OSError):
                pass

    @staticmethod
    def _overview(data):
        """Item prices in the primary currency, and how much of each currency one of it buys."""
        names = {item["id"]: item["name"] for item in data["items"]}
        core = data["core"]
        return {"items": {names[line["id"]]: line["primaryValue"] for line in data["lines"]
                          if line["id"] in names and line.get("primaryValue")},
                "rates": {**core["rates"], core["primary"]: 1},
                "icons": {item["id"]: item.get("image") for item in core.get("items", [])}}

    def worth(self, text):
        """The Worth of loot like "3x Regal Orb", or None if it has no price."""
        if is_random(text):
            return None
        types = self._cache.get(self.league, {}).get("types", {})
        count, name = split_count(text)
        where = {item: overview for overview in types.values() for item in overview["items"]}
        item = find(name, where)
        if item is None or not count:
            return None
        value, rates = count * where[item]["items"][item], where[item]["rates"]
        if "divine" not in rates or "exalted" not in rates:
            return None
        divine, exalted = value * rates["divine"], value * rates["exalted"]
        total, unit = (divine, "div") if divine >= 1 else (exalted, "ex")
        return Worth(total, count, unit, divine, exalted)

    def total(self, texts):
        """All this loot together: (whole divine orbs, the rest in exalted orbs, loot without a price)."""
        worths = [self.worth(text) for text in texts]
        priced = [w for w in worths if w]
        divine = sum(w.divine for w in priced)
        whole = int(divine + 1e-9)
        rest = max(0, divine - whole) / divine * sum(w.exalted for w in priced) if divine else 0
        return whole, _short(rest) if rest >= .005 else "0", len(worths) - len(priced)

    def price(self, text):
        """What to show beside loot in the list."""
        if is_random(text):
            return ""
        if not self.updated():
            return "no prices yet"
        worth = self.worth(text)
        return f"{worth.text} {worth.unit}" if worth else "no price"

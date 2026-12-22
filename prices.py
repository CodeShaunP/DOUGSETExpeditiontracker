"""Prices from poe.ninja for the loot in the list.

Uses only the economy endpoints described on https://poe.ninja/docs/api. They are free to use
but ask for restraint, so prices are kept on disk and fetched again at most once an hour.
"""
import json
import re
import time
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

import requests

API = "https://poe.ninja/poe2/api/economy/"
HEADERS = {"User-Agent": "expedition-loot-overlay/1.0"}
TYPES = ["Currency", "Runes", "Expedition", "Verisium", "Ritual", "Fragments", "Abyss", "UncutGems",
         "LineageSupportGems", "Essences", "SoulCores", "Idols", "Delirium", "Breach", "Forgemarks"]
DEFAULT_LEAGUE = "Conquerors of Wraeclast"
REFRESH_SECONDS = 3600       # poe.ninja's own PoE 2 prices change about once an hour
RETRY_SECONDS = 300          # after a failure; doubles each time, up to an hour
SAME_WORD = 0.76      # Bear and Boar score 0.75


class NoPrices(Exception):
    """poe.ninja answered, but has nothing for this league."""


def split_count(text):
    """"3x Regal Orb" is (3, "Regal Orb")."""
    found = re.match(r"\s*(\d+)\s*[x×]\s*(.+)", text, re.IGNORECASE)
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


class Prices:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.league = self._load("settings.json").get("league") or DEFAULT_LEAGUE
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

    def choose(self, league):
        self.league = league
        self.error, self._failures, self._retry_at = None, 0, 0
        self._store("settings.json", {"league": league})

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
                etag = old.get(kind, {}).get("etag")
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

    @staticmethod
    def _overview(data):
        """Item prices in the primary currency, and how much of each currency one of it buys."""
        names = {item["id"]: item["name"] for item in data["items"]}
        core = data["core"]
        return {"items": {names[line["id"]]: line["primaryValue"] for line in data["lines"]
                          if line["id"] in names and line.get("primaryValue")},
                "rates": {**core["rates"], core["primary"]: 1}}

    def price(self, text):
        """What to show beside loot like "3x Regal Orb": the worth of all three together."""
        types = self._cache.get(self.league, {}).get("types")
        if not types:
            return "no prices yet"
        count, name = split_count(text)
        where = {item: overview for overview in types.values() for item in overview["items"]}
        item = find(name, where)
        if item is None:
            return "no price"
        value, rates = count * where[item]["items"][item], where[item]["rates"]
        if value * rates.get("divine", 0) >= 1 or "exalted" not in rates:
            return f"{_short(value * rates['divine'])} div" if "divine" in rates else "no price"
        return f"{_short(value * rates['exalted'])} ex"

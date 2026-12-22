from pathlib import Path

import cv2
import numpy as np
import pytest
import requests

from test_overlay import REF, SHORT      # also makes the tracker's modules importable
import prices
from detector import Detector
from prices import DEFAULT_LEAGUE, TYPES, Prices, find, split_count
from reader import read_line
from tracker import Tracker

# Shaped like poe.ninja's answers: some leagues are priced in divine orbs, others in exalted orbs.
ICON = "https://assets.poe.ninja/divine.webp"
CORE = {"items": [{"id": "divine", "image": ICON}, {"id": "exalted", "image": "https://example.com/x.webp"}],
        "primary": "divine", "secondary": "chaos", "rates": {"chaos": 27.59, "exalted": 302.7}}
STANDARD = {"primary": "exalted", "secondary": "chaos", "rates": {"chaos": 0.67, "divine": 0.05}}
ITEMS = {"Currency": {"Divine Orb": 1, "Exalted Orb": 0.0033, "Regal Orb": 0.00233, "Hinekora's Lock": 536.2},
         "Expedition": {"Thaumaturgic Flux (Level 16)": 0.00296, "Thaumaturgic Flux (Level 18)": 0.00492},
         "Ritual": {"Medved's Saga": 0.114}}


class Site:
    """Stands in for poe.ninja and notes what is asked of it."""

    def __init__(self, monkeypatch):
        self.asked, self.down, self.core = [], False, CORE
        self.icons = []
        monkeypatch.setattr(prices.requests.Session, "get", self.get)
        monkeypatch.setattr(prices.requests, "get", self.get_icon)

    def get_icon(self, url, headers=None, timeout=None):
        self.icons.append(url)
        answer = requests.Response()
        answer.status_code, answer._content = 200, b"picture"
        return answer

    def get(self, url, params=None, headers=None, timeout=None):
        self.asked.append((url, params, headers))
        if self.down:
            raise requests.ConnectionError("no network")
        answer = requests.Response()
        answer.status_code = 200
        if url.endswith("/leagues"):
            answer.json = lambda: [{"id": n, "name": n} for n in (DEFAULT_LEAGUE, "Standard")]
        elif params["league"] == "Gone":
            answer.status_code = 404
        elif headers:
            answer.status_code = 304
        else:
            items = ITEMS.get(params["type"], {})
            answer.headers["ETag"] = "tag"
            answer.json = lambda: {"core": self.core,
                                   "items": [{"id": n.lower(), "name": n} for n in items] + [{"id": "x", "name": "Unpriced"}],
                                   "lines": [{"id": n.lower(), "primaryValue": v} for n, v in items.items()]}
        return answer


@pytest.fixture
def site(monkeypatch):
    return Site(monkeypatch)


def test_loot_is_read_from_the_panel():
    read = [[read_line(r.reward) for r in Detector().search(f)] for f in (REF, SHORT)]
    assert read == [["1x Medved's Saga", "3x Greater Regal Orb"],
                    ["1x Ancient Rune of Control", "1x Rune of Accumulation", "1x Rune of Liberation",
                     "1x Rune of the Hunt", "1x Thaumaturgic Flux (Level 18)"]]


def test_loot_name_is_saved_with_the_choice(tmp_path):
    t = Tracker(tmp_path)
    t.detector.search(REF)
    t.scan(REF, 1)
    t.click(600, 250, 1)
    t.read_loot()
    assert Tracker(tmp_path).choices[0]["loot"] == "1x Medved's Saga"


def test_split_count():
    assert split_count("3x Regal Orb") == (3, "Regal Orb")
    assert split_count("Regal Orb") == (1, "Regal Orb")
    assert split_count("Runes gain: 1xOlroth's Saga") == (1, "Olroth's Saga")      # as read in the game
    assert split_count("Runes gain: 3x Regal Orb") == (3, "Regal Orb")
    assert split_count("gain 2x more: 13x Regal Orb") == (13, "Regal Orb")


def test_find_does_not_mix_up_similar_items():
    names = ["Greater Storm Rune", "Storm Rune", "Oisín's Oath", *ITEMS["Expedition"], "Medved's Saga", "Boar Idol"]
    assert find("Medvads Saga", names) == "Medved's Saga"
    assert find("StormRune", names) == "Storm Rune"
    assert find("Oisin's Oath", names) == "Oisín's Oath"
    assert find("Thaumaturgic Flux (Level 18)", names) == "Thaumaturgic Flux (Level 18)"
    for other in ("Lesser Storm Rune", "Thaumaturgic Flux (Level 17)", "Olroth's Saga", "Bear Idol", ""):
        assert find(other, names) is None


def test_divine_from_one_divine_up_and_exalted_below(tmp_path, site):
    p = Prices(tmp_path)
    assert p.price("1x Regal Orb") == "no prices yet"
    assert p.refresh(1000)
    assert p.price("3x Regal Orb") == "2.1 ex"          # all three together
    assert p.price("1x Medved's Saga") == "34.5 ex"
    assert p.price("9x Medved's Saga") == "1 div"
    assert p.price("1x Hinekora's Lock") == "536 div"
    assert p.price("1x Thaumaturgic Flux (Level 18)") == "1.5 ex"
    assert p.price("1x Unpriced") == p.price("1x Something Else") == p.price("") == "no price"


def test_league_priced_in_exalted_orbs(tmp_path, site):
    site.core = STANDARD
    p = Prices(tmp_path)
    p.refresh(1000)
    assert p.price("1x Hinekora's Lock") == "26.8 div"
    assert p.price("5x Divine Orb") == "5 ex"


def test_asks_once_an_hour_and_only_for_changes(tmp_path, site):
    Prices(tmp_path).refresh(1000)
    assert len(site.asked) == 1 + len(TYPES)
    again = Prices(tmp_path)                            # restarting doesn't ask again
    assert not again.refresh(4500) and again.price("1x Divine Orb") == "1 div"
    site.asked.clear()
    assert again.refresh(4601)
    assert all(headers == {"If-None-Match": "tag"} for _, _, headers in site.asked[1:])
    assert again.price("1x Divine Orb") == "1 div" and again.updated() == 4601


def test_old_prices_stay_when_the_site_is_down(tmp_path, site):
    p = Prices(tmp_path)
    p.refresh(1000)
    site.down = True
    p.refresh(5000)
    asked = len(site.asked)
    assert "5 min" in p.error and p.price("1x Divine Orb") == "1 div"
    assert not p.refresh(5299) and len(site.asked) == asked
    p.refresh(5300)
    assert "10 min" in p.error
    site.down = False
    p.refresh(5900)
    assert p.error is None


def test_league_choice_is_kept(tmp_path, site):
    p = Prices(tmp_path)
    assert p.league == DEFAULT_LEAGUE
    p.refresh(1000)
    assert p.leagues == [DEFAULT_LEAGUE, "Standard"]
    p.choose("Standard")
    assert p.price("1x Divine Orb") == "no prices yet"
    assert p.refresh(1001) and Prices(tmp_path).league == "Standard"
    p.choose("Gone")
    p.refresh(1002)
    assert p.error == "poe.ninja has no prices for Gone"


def test_one_of_a_stack(tmp_path, site):
    p = Prices(tmp_path)
    p.refresh(1000)
    worth = p.worth("3x Exalted Orb")
    assert (worth.text, worth.each, worth.unit) == ("3", "1", "ex")
    worth = p.worth("9x Medved's Saga")
    assert (worth.text, worth.each, worth.unit) == ("1", "0.11", "div")       # both in the unit of the stack
    assert p.worth("1x Unpriced") is None


def on_screen(name):
    """A cropped screenshot on a plain game-sized screen."""
    panel = cv2.imread(str(Path(__file__).with_name(name)))
    frame = np.full((1440, 2560, 3), 40, np.uint8)
    frame[100:100 + panel.shape[0], 100:100 + panel.shape[1]] = panel
    return frame


def test_tooltip_words_before_the_reward(tmp_path, site):
    p = Prices(tmp_path)
    p.refresh(1000)
    frame = on_screen("saga.png")
    [row] = Detector().search(frame)
    assert read_line(row.reward) == "1x Olroth's Saga"
    cv2.rectangle(frame, (150, 183), (430, 226), (20, 20, 20), -1)
    cv2.putText(frame, "Runes gain:", (200, 213), cv2.FONT_HERSHEY_DUPLEX, .9, (230, 230, 230), 1, cv2.LINE_AA)
    [row] = Detector().search(frame)
    text = read_line(row.reward)
    assert text.startswith("Runes gain") and split_count(text) == (1, "Olroth's Saga")


def test_random_uniques_are_ignored(tmp_path, site):
    panel = cv2.imread(str(Path(__file__).with_name("unique.png")))
    frame = np.full((1440, 2560, 3), 40, np.uint8)
    frame[60:60 + panel.shape[0], 100:100 + panel.shape[1]] = panel
    read = [read_line(r.reward) for r in Detector().search(frame)]
    assert read == ["Unique Sword", "Unique Two Hand Mace"]
    p = Prices(tmp_path)
    p.refresh(1000)
    for text in [*read, "1x UNIQUE Something New"]:         # the word decides, whatever the item
        assert p.worth(text) is None and p.price(text) == ""


def test_currency_pictures_are_fetched_once_from_poe_ninja_only(tmp_path, site):
    p = Prices(tmp_path)
    p.refresh(1000)
    p.refresh(5000)
    assert site.icons == [ICON]
    assert p.icon("div").read_bytes() == b"picture" and not p.icon("ex").exists()


def test_every_open_row_is_read_once(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr("tracker.read_line", lambda image: calls.append(1) or f"loot {len(calls)}")
    t = Tracker(tmp_path)
    t.detector.search(REF)
    t.scan(REF, 1)
    t.read_loot()
    t.scan(REF, 1.2)
    t.read_loot()
    assert [r.loot for r in t.rows] == ["loot 1", "loot 2"] and len(calls) == 2
    covered = REF.copy()
    covered[215:265, 650:790] = 15                      # a tooltip over the first reward
    t.scan(covered, 1.4)
    assert [r.loot for r in t.rows] == ["loot 1", "loot 2"] and [r.read for r in t.rows] == [False, True]
    t.scan(np.zeros_like(REF), 3)
    assert t.rows == []


def test_map_total(tmp_path, site):
    p = Prices(tmp_path)
    p.refresh(1000)
    assert p.total([]) == (0, "0", 0)
    assert p.total(["2x Divine Orb"]) == (2, "0", 0)
    # .114 + .00699 of a divine orb is 36.6 exalted orbs
    assert p.total(["1x Medved's Saga", "3x Regal Orb", "Unique Sword", "1x Unpriced"]) == (0, "36.6", 2)
    assert p.total(["1x Hinekora's Lock", "1x Medved's Saga"]) == (536, "95", 0)
    assert p.total(["9x Medved's Saga"]) == (1, "7.9", 0)          # small loot adds up to divine orbs
    site.core = STANDARD
    p.choose("Standard")
    p.refresh(1001)
    assert p.total(["30x Divine Orb"]) == (1, "10", 0)


def test_amount_covered_by_a_tooltip_is_remembered(tmp_path):
    """"3x The Greatwolf's Rune of Claws" was once saved as "he Greatwolf's Rune of Claws"."""
    clean = on_screen("saga.png")
    covered = clean.copy()
    cv2.rectangle(covered, (150, 183), (690, 226), (20, 20, 20), -1)        # up to inside the name
    t = Tracker(tmp_path)
    t.detector.search(clean)
    t.scan(clean, 1)
    t.read_loot()
    for now in (1.2, 1.4):
        t.scan(covered, now)
        t.read_loot()
    assert "1x" not in read_line(t.rows[0].reward)
    assert t.rows[0].loot == "1x Olroth's Saga"
    choice = t.click(400, 200, 1.6)
    t.read_loot()
    assert choice["loot"] == "1x Olroth's Saga"


def test_split_count_after_other_tooltips():
    """As read in the game: words of a rune's tooltip in front of the reward."""
    assert split_count("Pune 1x Lesser Jeweller's Orb") == (1, "Lesser Jeweller's Orb")
    assert split_count("e1x Swift Alloy") == (1, "Swift Alloy")
    assert split_count("Bond Rune2x Gemcutter's Prism") == (2, "Gemcutter's Prism")

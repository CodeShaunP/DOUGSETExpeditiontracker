"""The relay's copy of the prices, with a stand-in for poe.ninja."""
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
import requests

from prices import Prices

LEAGUE = "Challenge & Co"
TYPES = 15


@pytest.fixture
def ask(relay, ninja):
    time.sleep(ninja.KEEP + .1)         # copies from the test before are due
    ninja.down, ninja.rate = False, 300
    ninja.asked.clear()

    def ask(league=LEAGUE, ip="10.2.0.1", method="GET"):
        return requests.request(method, relay.replace("ws", "http", 1) + "/prices", params={"league": league},
                                headers={"CF-Connecting-IP": ip}, timeout=30)
    return ask


def test_poe_ninja_is_asked_once_for_everyone(ask, ninja):
    with ThreadPoolExecutor(8) as pool:
        answers = [a.json() for a in pool.map(lambda _: ask(), range(8))]
    assert len(ninja.asked) == 1 + TYPES
    assert all("github.com/CodeShaunP/DOUGSETExpeditiontracker" in agent for *_, agent in ninja.asked)
    for answer in answers:
        assert answer["leagues"] == [LEAGUE, "Standard", "Empty"] and answer["age"] < ninja.KEEP
        assert answer["types"] == {
            kind: {"items": items, "rates": {"exalted": 300, "divine": 1},
                   "icons": {"divine": "https://assets.poe.ninja/d.webp"}}
            for kind, items in (("Currency", {"Divine Orb": 1}), ("Ritual", {"Oisín's Oath": .5}))}


def test_an_old_copy_is_renewed_only_where_it_changed(ask, ninja):
    before = ask().json()
    time.sleep(ninja.KEEP + .1)
    ninja.asked.clear()
    assert ask().json()["types"] == before["types"]
    assert sum(tag is not None for _, _, tag, _ in ninja.asked) == 3        # the leagues and two types
    ninja.rate = 400
    time.sleep(ninja.KEEP + .1)
    assert ask().json()["types"]["Currency"]["rates"]["exalted"] == 400


def test_the_old_copy_stays_while_poe_ninja_is_down(ask, ninja):
    before = ask().json()
    ninja.down = True
    time.sleep(ninja.KEEP + .1)
    ninja.asked.clear()
    answer = ask().json()
    assert answer["types"] == before["types"] and answer["age"] >= ninja.KEEP
    asked = len(ninja.asked)
    assert asked == 2                   # the leagues and the first type, then it waits
    ask()
    assert len(ninja.asked) == asked
    assert ask("Standard").status_code == 503          # never had a copy of these
    ninja.down = False
    time.sleep(ninja.KEEP)
    assert ask().json()["age"] < ninja.KEEP


def test_only_leagues_that_exist_are_looked_up(ask, ninja):
    for league in ("Nonsense", "", "Empty"):
        answer = ask(league).json()
        assert answer["types"] == {} and LEAGUE in answer["leagues"]
    assert {query.get("league") for _, query, *_ in ninja.asked} == {None, "Empty"}
    assert ask(method="POST").status_code == 405


def test_one_address_can_not_flood_it(ask):
    assert {ask(ip="10.2.9.9").status_code for _ in range(25)} == {200, 429}


def test_the_tracker_reads_it(ask, relay, tmp_path):
    prices = Prices(tmp_path, relay.replace("ws", "http", 1))
    prices.icon("div").write_bytes(b"picture")          # nothing to fetch from the real site
    prices.choose(LEAGUE)
    assert prices.refresh() and prices.error is None
    assert prices.price("3x Oisin's Oath") == "1.5 div" and prices.leagues == [LEAGUE, "Standard", "Empty"]
    prices.choose("Nonsense")
    assert prices.refresh() and prices.error == "poe.ninja has no prices for Nonsense"

"""Trackers playing together through a real relay on this computer."""
import json
import secrets
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from itertools import count
from pathlib import Path

import numpy as np
import pytest
from websockets.sync.client import connect

import party
from party import Party, checked, new_code, read_code, replay, checked_blasts
from detector import Detector
import test_overlay
from test_overlay import screen
from tracker import Tracker

addresses = count(1)
REF, SHORT = screen(), screen(panel=test_overlay.SHORT)      # two remnants, on the same game screen
UPPER, LOWER = (700, 310), (700, 420)       # the two combinations of REF
SHORT_ROW = 600, 240
KNOWN_SIZE = Detector()
KNOWN_SIZE.search(REF)          # takes a second, so only once


def until(check, seconds=8):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return
        time.sleep(.02)
    assert check()


class Player:
    """One person's tracker, with a connection that a test can cut."""

    def __init__(self, folder, relay):
        self.folder, self.clock = folder, 100
        self.cut, self.socket = False, None
        self.t = Tracker(folder)
        self.t.detector.ratio = KNOWN_SIZE.ratio
        self.p = Party(self.t, relay)
        self.address = f"10.1.0.{next(addresses)}"      # the relay limits connections per address

    @contextmanager
    def connect(self, url, **more):
        if self.cut:
            raise OSError("no network")
        with connect(url, proxy=None, additional_headers={"CF-Connecting-IP": self.address}, **more) as self.socket:
            yield self.socket

    def lose(self):
        self.cut = True
        self.socket.close()
        until(lambda: not self.p.online)

    def open(self, panel):
        """Opens a remnant, long after the last one."""
        self.clock += 1000
        self.t.scan(np.zeros_like(panel), self.clock - 500)
        self.t.scan(panel, self.clock)

    def pick(self, panel, at):
        self.open(panel)
        return self.t.click(*at, self.clock)

    @property
    def runes(self):
        return [[self.t.name(r) for r in c["carried"]] for c in list(self.t.choices)]


@pytest.fixture
def players(relay, tmp_path, monkeypatch):
    """Makes players, each with a connection of its own."""
    made, here = [], threading.local()
    talk = Party._talk

    def talk_as_player(self, *args):
        here.player = next(p for p in made if p.p is self)
        return talk(self, *args)
    monkeypatch.setattr(Party, "_talk", talk_as_player)
    monkeypatch.setattr(party, "connect", lambda url, **more: here.player.connect(url, **more))

    def make(n, folder=None):
        new = [Player(folder or tmp_path / secrets.token_hex(4), relay) for _ in range(n)]
        made.extend(new)
        for p in new:
            p.p.begin()
        return new
    yield make
    for p in made:
        p.p.leave()


def together(players, n=4):
    everyone = players(n)
    everyone[0].p.start()
    until(lambda: everyone[0].p.online)
    for friend in everyone[1:]:
        friend.p.join(everyone[0].p.code)
    until(lambda: all(p.p.online and p.p.people == n for p in everyone))
    return everyone


def same(everyone, runes):
    until(lambda: all(p.runes == runes for p in everyone))


def test_four_players(players):
    everyone = host, a, b, c = together(players)
    assert [p.p.host for p in everyone] == [True, False, False, False]
    first = host.pick(REF, UPPER)
    runes = host.runes[0]
    same(everyone, [runes])
    first["loot"] = "3x Regal Orb"          # what read_loot does
    host.t.share("update", first)
    until(lambda: all(p.t.choices[0].get("loot") == "3x Regal Orb" for p in everyone))
    assert a.t.choices[0]["reward"] is None and a.t.need_have() == host.t.need_have()

    a.pick(SHORT, SHORT_ROW)                # another remnant, by someone else
    same(everyone, [runes, a.runes[1]])
    changed = b.pick(REF, LOWER)            # the first remnant again: a change, not one more
    same(everyone, [[b.t.name(r) for r in changed["carried"]], a.runes[1]])
    until(lambda: not (host.folder / first["reward"]).exists())
    assert b.runes[0] != runes

    c.t.remove(c.t.choices[0]["id"])
    same(everyone, a.runes[1:])
    assert not a.p.can_clear and host.p.can_clear
    host.t.reset()
    same(everyone, [])
    assert not list(a.folder.glob("reward*"))


def test_changing_the_choice_in_an_open_panel(players):
    host, friend = together(players, 2)
    host.pick(REF, UPPER)
    friend.pick(SHORT, SHORT_ROW)
    until(lambda: len(host.t.choices) == 2)
    host.t.click(*LOWER, host.clock + 1)    # not the last of the list any more
    same([host, friend], [host.runes[0], friend.runes[1]])
    assert len(host.t.choices) == 2
    host.t.reset()
    same([friend], [])
    friend.t.click(*SHORT_ROW, friend.clock + 1)       # its line is gone, so this is a new one
    until(lambda: len(host.t.choices) == 1)


def test_own_list_goes_along_or_comes_back(players):
    host, friend = players(2)
    host.pick(REF, UPPER)
    friend.pick(SHORT, SHORT_ROW)
    before, pictures = list(friend.t.choices), sorted(friend.folder.glob("reward*"))
    host.p.start()
    until(lambda: host.p.online)
    friend.p.join(host.p.code)
    same([host, friend], host.runes[:1])
    friend.p.leave()
    assert friend.t.choices == before and sorted(friend.folder.glob("reward*")) == pictures and pictures
    until(lambda: host.p.people == 1)
    host.p.leave()
    assert len(host.t.choices) == 1 and host.p.status() is None


def test_lost_connection(players):
    host, friend = together(players, 2)
    host.pick(REF, UPPER)
    until(lambda: len(friend.t.choices) == 1 and not host.p.pending)
    friend.lose()
    friend.pick(SHORT, SHORT_ROW)
    assert len(friend.t.choices) == 2 and "not connected" in friend.p.status()
    host.t.remove(host.t.choices[0]["id"])
    time.sleep(.3)
    assert len(friend.t.choices) == 2       # its own tracker keeps working
    friend.cut = False
    same([host, friend], friend.runes[1:])


def test_host_clears_while_offline(players):
    host, friend = together(players, 2)
    host.pick(REF, UPPER)
    until(lambda: len(friend.t.choices) == 1 and not host.p.pending)
    host.lose()
    host.t.reset()
    friend.pick(SHORT, SHORT_ROW)           # the next map, which the host hasn't seen
    host.cut = False
    until(lambda: host.p.online)
    same([host, friend], friend.runes[-1:])


def test_restart_during_a_party(players):
    host, friend = together(players, 2)
    host.pick(REF, UPPER)
    same([friend], host.runes)
    host.lose()
    host.pick(SHORT, SHORT_ROW)
    again, = players(1, host.folder)        # the tracker was closed and started again
    assert again.p.host and again.p.pending
    same([again, friend], host.runes)
    assert again.t.choices[0]["reward"]
    host.p._turn += 1                       # so that the old one doesn't come back
    host.p.code = None


def test_wrong_code_keeps_everything(players):
    player, = players(1)
    player.pick(REF, UPPER)
    before = list(player.t.choices)
    player.p.join(new_code())
    until(lambda: player.p.code is None)
    assert player.p.status() == "There is no party with this code" and player.t.choices == before


def test_typed_name_reaches_the_party(players):
    host, friend = together(players, 2)
    choice = host.pick(REF, UPPER)
    until(lambda: len(friend.t.choices) == 1)
    host.t.rename(choice["carried"][0], "Mine")
    same([friend], [["Mine"]])


def test_no_pictures_or_files_are_sent(tmp_path):
    t = Tracker(tmp_path)
    p = Party(t, "ws://unused")
    p.joined = True
    t.detector.ratio = KNOWN_SIZE.ratio
    t.scan(REF, 1)
    t.click(*UPPER, 1)
    pick = p.pending[0]["pick"]
    assert set(pick) == {"id", "carried", "runes", "remnant", "slots"} and pick["slots"] == [2] and pick["carried"] == ["Bloodletting"]
    assert pick["remnant"][0] == ["Rage", "Vision", "Bloodletting", "Moon", "Time", "Wisdom"]
    assert len(json.dumps(p.pending[0])) < 1000


def test_nothing_changes_without_a_party(tmp_path):
    t = Tracker(tmp_path)
    p = Party(t, "")
    t.detector.ratio = KNOWN_SIZE.ratio
    t.scan(REF, 1)
    t.click(*UPPER, 1)
    t.reset()
    assert not p.pending and p.can_clear and p.status() is None and not (tmp_path / "party.json").exists()


def test_old_and_strange_files(tmp_path):
    (tmp_path / "state.json").write_text('{"names": {}, "choices": [{"carried": [], "reward": "r.png", "loot": ""}]}')
    (tmp_path / "party.json").write_text('{"code": 1')
    t = Tracker(tmp_path)
    assert t.choices[0]["id"] and Party(t, "ws://unused").code is None
    t.remove(t.choices[0]["id"])
    assert t.choices == []


def test_picks_from_the_relay_can_not_name_files():
    pick = {"id": "a", "carried": ["Bond", None], "loot": "Orb", "reward": "../../x"}
    assert checked([pick]) == [{"id": "a", "carried": ["Bond", None], "loot": "Orb"}]
    for bad in ({"id": 1, "carried": []}, {"id": "a", "carried": [1]}):
        with pytest.raises(ValueError):
            checked([bad])


def test_replay():
    a, b = ({"id": i, "carried": []} for i in "ab")
    assert replay([a], [{"type": "pick", "pick": b}, {"type": "remove", "id": "a"}]) == [b]
    assert replay([], [{"type": "update", "pick": a}]) == []
    assert replay([a, b], [{"type": "clear", "ids": ["a", "x"]}]) == [b]


def test_typed_codes():
    assert read_code(" abcd-2345 ") == "ABCD2345" and read_code("ABCD2340") is None and read_code("ABC") is None
    assert read_code(new_code())


def test_the_program_starts():
    main = Path(party.__file__).with_name("overlay.py")
    done = subprocess.run([sys.executable, main, "--help"], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and "--relay" in done.stdout, done.stderr


def test_places_on_the_map_reach_everyone(players):
    host, friend = everyone = together(players, 2)
    first = host.pick(REF, UPPER)
    host.t.set_spot(first["id"], "eJxj")
    until(lambda: [c.get("spot") for c in friend.t.choices] == ["eJxj"])
    changed = host.t.click(*LOWER, host.clock)      # another choice in the same remnant
    assert changed["spot"] == "eJxj"
    friend.pick(REF, UPPER)                 # the friend picks there too, so takes over the place
    until(lambda: all([c.get("spot") for c in p.t.choices] == ["eJxj"] for p in everyone))
    assert friend.t.choices[0]["reward"]


def test_equal_remnants_at_other_places(players):
    host, friend = together(players, 2)
    first = host.pick(REF, UPPER)
    until(lambda: len(friend.t.choices) == 1)
    friend.open(REF)
    second = friend.t.click(*UPPER, friend.clock, {first["id"]})
    until(lambda: not friend.p.pending)
    assert [c["id"] for c in friend.t.choices] == [first["id"], second["id"]]
    same([host], friend.runes)


def test_the_hosts_runes_warn_everyone(players):
    host, friend, other = players(3)
    host.t.warn, friend.t.warn, other.t.warn = {"Rage"}, {"Moon"}, set()
    host.pick(SHORT, SHORT_ROW)
    host.p.start()
    until(lambda: host.p.online)
    for p in (friend, other):
        p.p.join(host.p.code)
    until(lambda: other.t.party_warn == friend.t.party_warn == {"Rage"} and host.p.people == 3)
    assert not other.t.arrived                      # what was there before isn't news
    choice = friend.pick(REF, UPPER)                # Rage isn't carried on
    assert friend.runes[-1] == ["Bloodletting"] and friend.t.unwanted(choice) == ["Moon", "Rage"]
    until(lambda: host.t.arrived and other.t.arrived)
    assert host.t.arrived == other.t.arrived == [["Rage"]] and not friend.t.arrived
    assert other.t.unwanted(other.t.choices[-1]) == ["Rage"]
    choice["loot"] = "3x Regal Orb"
    friend.t.share("update", choice)
    until(lambda: other.t.choices[-1].get("loot"))
    assert len(other.t.arrived) == 1                # the same pick warns once
    host.t.warn = {"Time"}                          # changed during the party
    until(lambda: other.t.party_warn == {"Time"})
    assert other.t.unwanted(other.t.choices[-1]) == ["Time"]
    other.p.leave()
    assert not other.t.party_warn


def test_an_old_relay_or_strange_warnings(tmp_path):
    p = Party(Tracker(tmp_path), "ws://unused")
    for warn, runes in ((None, set()), ("Rage", set()), (["Rage", 1, "Nonsense"], {"Rage"})):
        p._received(p._turn, {"picks": [], "people": 1, "host": False, "warn": warn})
        assert p.tracker.party_warn == runes


def test_the_hosts_explosives_reach_everyone(players):
    host, friend, late = players(3)
    host.p.start()
    until(lambda: host.p.online)
    friend.p.join(host.p.code)
    until(lambda: friend.p.online)
    host.t.explosives_left(5, False, [])
    first, second = {"area": 2 ** 39, "at": [1.5, -2.0]}, {"area": 2 ** 39, "at": [30.0, 4.0]}
    host.t.explosives_left(4, True, [dict(first)])
    until(lambda: friend.t.explosives() == ([first], False))
    host.t.explosives_left(2, True, [dict(second)])
    host.t.set_blast_spot(host.t.blasts[0], "abcd")
    all_ = [{**first, "spot": "abcd"}, None, second]
    until(lambda: friend.t.explosives() == (all_, False))
    host.t.explosives_left(3, True, [])                 # took one back
    until(lambda: friend.t.explosives() == (all_[:2], False))
    host.t.explosives_left(3, False, [])
    until(lambda: friend.t.explosives() == (all_[:2], True))
    late.p.join(host.p.code)
    until(lambda: late.t.explosives() == (all_[:2], True))
    assert not friend.t.blasts
    host.t.reset()
    until(lambda: friend.t.explosives() == late.t.explosives() == ([], False))
    friend.t.blasts = [second]
    friend.p.leave()
    assert friend.t.explosives() == ([second], False)   # its own again


def test_strange_explosives():
    assert checked_blasts(None) == checked_blasts("ab") == []
    assert checked_blasts([None, 1, {"area": "x", "at": [1, 2]}, {"area": 1, "at": [1]}, {"area": 1, "at": [1, 2], "spot": 3}]
                          ) == [None] * 4 + [{"area": 1, "at": [1.0, 2.0]}]

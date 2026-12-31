"""The relay by itself, spoken to directly."""
import json
import secrets
from itertools import count

import pytest

pytest.importorskip("websockets")
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect

ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
addresses = count(1)
ROWS = [["Bond", "Rage", "Moon"], ["Bond", "Fire", "Cold", "Moon"], ["Life", "Soul"], ["Bond", "Sky", "Stone"]]


def code():
    return "".join(secrets.choice(ALPHABET) for _ in range(8))


class Player:
    def __init__(self, relay, party, create=False, member=None, ip=None, **hello):
        self.member = member or secrets.token_hex(16)
        # The relay limits connections per address, so every player here gets one.
        ip = ip or f"10.0.0.{next(addresses)}"
        self.open = connect(f"{relay}/party/{party}", proxy=None, additional_headers={"CF-Connecting-IP": ip})
        self.socket = self.open.__enter__()
        self.n = 0
        self.say(type="hello", member=self.member, create=create, **hello)

    def say(self, **message):
        self.socket.send(json.dumps(message))

    def do(self, **message):
        """Sends a change and returns the list that answers it."""
        self.n += 1
        self.say(n=self.n, **message)
        while (answer := self.next()).get("ack") != self.n:
            pass
        return answer

    def pick(self, id, carried=("Bond",), **more):
        return self.do(type="pick", pick={"id": id, "carried": list(carried), **more})

    def next(self):
        return json.loads(self.socket.recv(timeout=5))

    def list(self, people):
        while (answer := self.next())["people"] != people:
            pass
        return answer

    def closed(self):
        with pytest.raises(ConnectionClosed) as e:
            while True:
                self.next()
        return e.value.rcvd.code


def ids(answer):
    return [p["id"] for p in answer["picks"]]


@pytest.fixture
def party(relay):
    name = code()
    host = Player(relay, name, create=True)
    assert host.next() == {"type": "list", "picks": [], "people": 1, "host": True}
    return name, host


def test_everyone_sees_changes_and_late_joiners_get_the_list(relay, party):
    name, host = party
    friend = Player(relay, name)
    assert friend.next()["host"] is False
    host.pick("a", ["Bond", None], loot="3x Regal Orb")
    assert friend.next()["picks"] == [{"id": "a", "carried": ["Bond", None], "loot": "3x Regal Orb"}]
    assert ids(friend.pick("b")) == ["a", "b"]
    late = Player(relay, name)
    assert ids(late.list(3)) == ["a", "b"]
    assert ids(late.do(type="remove", id="a")) == ["b"]
    host.list(3)
    assert ids(host.next()) == ["b"]
    late.socket.close()
    assert host.list(2)["people"] == 2


def test_a_remnant_counts_once(relay, party):
    name, host = party
    friend = Player(relay, name)
    host.pick("a", remnant=ROWS)
    host.pick("other", remnant=[["Oath", "Time"]])
    covered = [["Bond", "", "Moon"], *ROWS[1:3]]        # a tooltip hides a rune and a whole row
    answer = friend.pick("b", ["Fire"], remnant=covered)
    assert ids(answer) == ["b", "other"] and "remnant" not in answer["picks"][0]
    assert ids(friend.pick("c", remnant=[ROWS[0], ["Oath"], ["Time"], ["Sky", "Soul"]])) == ["b", "other", "c"]
    assert ids(friend.pick("d")) == ["b", "other", "c", "d"]        # unknown remnant


def test_equal_remnants(relay, party):
    """The same combinations, but another carried slot or known to be somewhere else."""
    _, host = party
    host.pick("a", remnant=ROWS, slots=[2])
    assert ids(host.pick("b", remnant=ROWS, slots=[1])) == ["a", "b"]
    assert host.do(type="update", pick={"id": "b", "carried": ["Bond"]})["picks"][1] == {"id": "b", "carried": ["Bond"]}
    assert ids(host.pick("c", remnant=ROWS, slots=[1])) == ["a", "c"]
    assert ids(host.pick("d", remnant=ROWS, slots=[1], elsewhere=["c"])) == ["a", "c", "d"]
    assert ids(host.pick("e", remnant=ROWS)) == ["e", "c", "d"]        # an older tracker doesn't tell the slot


def test_update_never_brings_a_pick_back(relay, party):
    _, host = party
    host.pick("a", remnant=ROWS)
    update = dict(type="update", pick={"id": "a", "carried": ["Bond"], "loot": "Orb"})
    assert host.do(**update)["picks"][0]["loot"] == "Orb"
    assert ids(host.pick("b", remnant=ROWS)) == ["b"]          # still knows its remnant after an update
    assert ids(host.do(**update)) == ["b"]


def test_only_the_host_clears(relay, party):
    name, host = party
    friend = Player(relay, name)
    host.pick("a")
    host.pick("b")
    assert ids(friend.do(type="clear", ids=["a", "b"])) == ["a", "b"]
    assert ids(host.do(type="clear", ids=["a"])) == ["b"]


def test_coming_back(relay, party):
    name, host = party
    host.pick("a")
    again = Player(relay, name, member=host.member)
    answer = again.next()
    assert answer["host"] and answer["people"] == 1 and ids(answer) == ["a"]
    assert host.closed() == 4001
    assert Player(relay, name, create=True, member=host.member).next()["host"]     # an answer that got lost


def test_wrong_codes(relay, party):
    assert Player(relay, code()).closed() == 4004
    assert Player(relay, party[0], create=True).closed() == 4009
    for bad in ("SHORT", "ABCDEFG0", "abcdefgh", "ABCDEFGHJ"):
        with pytest.raises(InvalidStatus) as e:
            Player(relay, bad)
        assert e.value.response.status_code == 404


def test_full_party(relay, party):
    friends = [Player(relay, party[0]) for _ in range(7)]
    friends[-1].list(8)
    assert Player(relay, party[0]).closed() == 4010


@pytest.mark.parametrize("junk", ["{", "null", "[]", '"x"', "x" * 9000, '{"type": "hello", "member": "me"}'])
def test_junk_instead_of_a_hello(relay, party, junk):
    with connect(f"{relay}/party/{party[0]}", proxy=None,
                 additional_headers={"CF-Connecting-IP": f"10.0.0.{next(addresses)}"}) as s:
        s.send(junk)
        with pytest.raises(ConnectionClosed) as e:
            s.recv(timeout=5)
        assert e.value.rcvd.code == 4000


def test_bad_changes_are_answered_but_do_nothing(relay, party):
    _, host = party
    for pick in (None, 1, {}, {"id": 5, "carried": []}, {"id": "a"}, {"id": "a", "carried": "Bond"},
                 {"id": "a", "carried": [1]}, {"id": "a", "carried": ["x" * 41]}, {"id": "x" * 33, "carried": []}):
        assert host.do(type="pick", pick=pick)["picks"] == []
    assert host.do(type="clear", ids="a")["picks"] == [] and host.do(type="??")["picks"] == []
    assert host.pick("a", loot="x" * 101, reward="C:\\file")["picks"] == [{"id": "a", "carried": ["Bond"]}]


def test_limits(relay, party):
    name, host = party
    for i in range(101):
        answer = host.pick(f"p{i}")
    assert len(answer["picks"]) == 100
    for _ in range(150):
        host.say(type="remove", id="none")
    assert host.closed() == 4008
    with pytest.raises(InvalidStatus) as e:
        for _ in range(21):
            Player(relay, name, ip="10.9.9.9").socket.close()
    assert e.value.response.status_code == 429


def test_spots_go_to_trackers_that_know_them(relay, party):
    name, host = party                      # like version 1.1.3, which doesn't say anything about spots
    new = Player(relay, name, spots=True)
    host.pick("a", remnant=ROWS)
    assert "spot" not in new.do(type="update", pick={"id": "a", "carried": ["Bond"], "spot": "no letters!"})["picks"][0]
    new.do(type="update", pick={"id": "a", "carried": ["Bond"], "spot": "eJxj+/=="})
    assert "spot" not in host.pick("b")["picks"][0]
    # The place stays known when someone changes the pick, or picks in the same remnant.
    host.do(type="update", pick={"id": "a", "carried": ["Bond"], "loot": "1x Regal Orb"})
    host.pick("c", ["Moon"], remnant=ROWS)
    last = new.do(type="remove", id="b")["picks"]
    assert last == [{"id": "c", "carried": ["Moon"], "spot": "eJxj+/=="}]


def test_a_full_party_with_spots_fits_in_one_message(relay, party):
    name, host = party
    new = Player(relay, name, spots=True)
    for i in range(100):
        answer = new.pick(f"{i:032d}", ["x" * 40] * 2, runes=["x" * 15] * 10, loot="y" * 100, spot="A" * 1500)
    assert len(answer["picks"]) == 100 and len(json.dumps(answer)) < 2 ** 18


def test_all_runes_of_a_pick_are_passed_on(relay, party):
    name, host = party
    runes = ["Bond", "", "Bloodletting"]
    assert host.pick("a", runes=runes, remnant=ROWS)["picks"][0]["runes"] == runes
    update = dict(type="update", pick={"id": "a", "carried": ["Bond"], "loot": "Orb"})     # from an older tracker
    assert host.do(**update)["picks"][0]["runes"] == runes
    assert "runes" not in host.pick("b", runes=["x" * 41])["picks"][1]


def test_only_the_host_chooses_the_warnings(relay, party):
    name, host = party
    friend = Player(relay, name)
    assert "warn" not in friend.do(type="warn", runes=["Moon"])
    assert host.do(type="warn", runes=["Bloodletting", "Rage"])["warn"] == ["Bloodletting", "Rage"]
    assert friend.pick("a")["warn"] == ["Bloodletting", "Rage"]
    for bad in (None, "Rage", [1], ["x" * 41], ["Rage"] * 51):
        assert host.do(type="warn", runes=bad)["warn"] == ["Bloodletting", "Rage"]
    assert Player(relay, name).list(3)["warn"] == ["Bloodletting", "Rage"]
    assert host.do(type="warn", runes=[])["warn"] == []


def test_explosives_are_the_hosts_and_only_for_those_who_know_them(relay, party):
    name, host = party
    knows = Player(relay, name, blasts=True)
    good = {"area": 5, "at": [1.5, -2], "spot": "abcd"}
    host.do(type="blast", at=0, blast={**good, "more": 1})
    assert "blasts" not in host.do(type="blasts", count=1, fired=False)
    assert knows.do(type="blast", at=0, blast=None)["blasts"] == [good]
    host.do(type="blast", at=5, blast=good)                             # leaves a gap
    for bad in (None, {"area": "x", "at": [1, 2]}, {"area": 1, "at": [1]}, {"area": 1, "at": [1, 1e9]}):
        host.do(type="blast", at=1, blast=bad)
        assert knows.do(type="blasts", count=0)["blasts"] == [good, None]
    host.do(type="blasts", count=1, fired=True)
    answer = knows.do(type="remove", id="none")
    assert answer["blasts"] == [good] and answer["fired"] is True

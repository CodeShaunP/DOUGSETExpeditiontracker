"""The leader's explosives: from the slot and the clicks to numbers on everyone's map."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from test_map import FIRST, HERE, START, WORLD, Player, World, window     # also makes the tracker's modules importable
from explosives import Slot
from gamemap import blast_id
from tracker import Tracker

TESTS = Path(__file__).parent
# 5 left and none placed, 4, 1 and 0 left, and after they went off.
SLOTS = np.split(cv2.imread(str(TESTS / "explosives.png")), 5)


def larger(image, scale):
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)


@pytest.mark.parametrize("scale", [1, 1.5, 2])
def test_reads_the_slot(scale):
    slot = Slot()
    seen = [slot.look(larger(s, scale), round(720 * scale)) for s in SLOTS]
    assert seen == [(5, False), (4, True), (1, True), (0, True), (0, False)]
    assert slot.look(np.zeros((130, 190, 3), np.uint8), 720) is None


def test_slot_that_reads_differently_at_two_sizes_is_not_used():
    texts = iter(["8", "3", "8", "x", "12", "12"])
    slot = Slot(lambda image: next(texts))
    assert [slot.look(SLOTS[0], 720) for _ in range(4)] == [None, None, (12, False), (12, False)]


def test_where_a_click_lands_on_the_map():
    """Measured in a recording: clicks, and where the icon then was from the player's mark."""
    p = Player()
    p.walk((440, 440))
    for click, icon in {(97, 241): (7.9, -4.3), (214, 272): (18.1, -.6), (-96, 135): (-9.9, -16.9),
                        (208, 314): (17.4, 4.3), (-98, 114): (-10.6, -19.7)}.items():
        [place] = p.f.blasts([p.f.aim(*click)])
        assert np.hypot(*(np.array(place) - HERE - icon)) < 1.3
    for _ in range(12):
        p.see(map_there=False)
    lost = p.f.aim(0, 300)
    for _ in range(12):
        p.see()
    assert p.f.area and p.f.blasts([lost]) == [None]


def aim(n, area=1):
    return {"area": area, "at": [float(n), 0.0]}


def places(t):
    return [b and b["at"][0] for b in t.blasts]


def test_placing_and_taking_back(tmp_path):
    t = Tracker(tmp_path)
    assert not t.explosives_left(5, False, [aim(9)])
    assert t.explosives_left(4, True, [aim(9), aim(1)]) and places(t) == [1]
    assert not t.explosives_left(4, True, [aim(7)])
    t.explosives_left(3, True, [aim(2)])
    t.explosives_left(4, True, [aim(7)])        # took one back
    assert places(t) == [1]
    t.explosives_left(2, True, [aim(3)])        # two at once, and only one click was seen
    assert places(t) == [1, None, 3]
    t = Tracker(tmp_path)                       # started again in between
    assert places(t) == [1, None, 3]
    t.explosives_left(2, True, [])
    t.explosives_left(1, True, [None])
    assert places(t) == [1, None, 3, None]
    t.explosives_left(5, False, [])
    assert t.explosives() == ([], False)


def test_detonated_ones_stay_until_the_next_expedition(tmp_path):
    t = Tracker(tmp_path)
    t.explosives_left(5, False, [])
    for n in (1, 2):
        t.explosives_left(5 - n, True, [aim(n)])
    for left in (3, 3):                         # the arrow is grey again, with two gone
        t.explosives_left(left, False, [])
        assert t.explosives() == ([aim(1), aim(2)], True)
    assert Tracker(tmp_path).explosives() == t.explosives()
    t.explosives_left(6, False, [])
    assert t.explosives() == ([], False)
    t.explosives_left(5, True, [aim(1)])
    t.explosives_left(3, False, [])             # one was placed without being seen
    assert places(t) == [1, None, None] and t.fired
    t.reset()
    assert t.explosives() == ([], False)


@pytest.mark.parametrize("zoom", [1, 1.3])
def test_the_others_see_them_in_the_same_places(zoom):
    host = Player()
    host.walk((440, 440), FIRST, (500, 520))
    at = [(430, 480), (450, 500), (470, 505), (540, 530)]
    corner = np.array(host.at) - HERE - host.f.area.at      # from the follower's places to the world's
    blasts = [{"area": host.f.area.number, "at": list(np.array(p) - corner)} for p in at] + [None]
    for i in range(len(blasts)):
        if spot := host.f.blast_spot(blasts, i):
            blasts[i]["spot"] = spot
    assert [bool(b and b.get("spot")) for b in blasts] == [True, False, False, True, False]
    other = Player(at=(620, 600), zoom=zoom)
    other.walk((560, 560), (600, 500), (520, 500))
    assert not any(other.f.blasts(blasts))
    for _ in range(60):
        other.f.look_for({blast_id(b): b["spot"] for b in blasts if b and b.get("spot")})
    seen = other.f.blasts(blasts)
    assert seen[4] is None
    for p, place in zip(at, seen):
        assert np.hypot(*((np.array(p) - other.at) * zoom + HERE - place)) < 3.5
    stranger = Player(World(3), at=(620, 600))
    stranger.walk((560, 560), (600, 500))
    assert not any(stranger.f.blasts(blasts))


def test_from_clicks_to_numbers(window, monkeypatch):
    """The slot, the clicks, the label and the map together."""
    clock = [100.0]
    for module in ("marks", "explosives", "overlay"):
        monkeypatch.setattr(f"{module}.time.monotonic", lambda: clock[0])
    t, watch, game = window.tracker, window.map, window.game
    slot, at = [SLOTS[0]], np.array(START, float)

    def look(step=(0, 0), times=1):
        for _ in range(times):
            at[:] += step
            clock[0] += .08
            watch.look(lambda area: WORLD.look(at))
            window.slot.look(lambda area: slot[0])

    def click(x, y):
        game.at = 10 + x, 20 + y
        window._tick()

    monkeypatch.setattr(window, "_grab_screen", lambda area: np.zeros((area["height"], area["width"], 3), np.uint8))
    look((3, 2), 14)
    choice = {"id": "a", "carried": ["=Bond"], "reward": None}
    t.choices = [choice]
    watch.places = {"a": (600, 400)}
    click(640 + 97, 241)
    look(times=2)
    assert t.blasts == []
    slot[0] = SLOTS[1]
    look(times=3)
    assert len(t.blasts) == 1 and t.blasts[0]["at"]
    click(640 - 96, 135)
    slot[0] = SLOTS[2]                          # three less, but one click
    look((1, 0), 3)
    assert [bool(b) for b in t.blasts] == [True, False, False, True]
    assert [bool(p) for p in watch.path] == [True, False, False, True]
    watch.places = {"a": (600, 400)}
    window._tick()
    assert window.marks.marks and not window.blast_path.mark.at       # not yet
    assert "4 explosives placed, 2 without a place" in window.status["text"]
    window.prices.set("blasts", "always")
    window._tick()
    assert window.marks.marks and window.blast_path.mark.at
    window.prices.set("blasts", "fired")
    slot[0] = SLOTS[4].copy()
    slot[0][:, :] = np.where(np.arange(190)[None, :, None] < 87, SLOTS[2], SLOTS[4])    # one left, a grey arrow
    look(times=3)
    assert t.fired
    window._tick()
    assert not window.marks.marks               # the numbers instead
    canvas = window.blast_path.mark.canvas
    assert [canvas.itemcget(i, "text") for i in canvas.find_all() if canvas.type(i) == "text"] == ["4", "1"]
    mark, (x, y) = window.blast_path.mark, watch.path[0]
    assert abs(mark.at[0] + mark.ring[0] - x) <= 1 and abs(mark.at[1] + mark.ring[1] - y) <= 1
    window._toggle_marks()
    window._tick()
    assert not mark.at
    window._toggle_marks()
    t.reset()
    look()
    watch.places = {"a": (600, 400)}
    window._tick()
    assert not mark.at


def test_only_the_host_counts_in_a_party(window):
    assert window.slot.wanted()
    window.tracker.party_blasts = [aim(1)], True
    assert not window.slot.wanted() and window.tracker.explosives() == ([aim(1)], True)

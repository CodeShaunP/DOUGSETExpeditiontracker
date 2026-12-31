"""The marks on the game's map, on a made-up area: its map slides slowly over ground that moves much faster."""
import base64
import tkinter as tk
import zlib
from pathlib import Path

import cv2
import numpy as np
import pytest

import gamemap
import overlay
from gamemap import HERE, HIGH, LEFT, UP, WIDE, Follower, read_spot, shrink, view
from marks import MapWatch
from test_traverse import FakeGame
from tracker import Tracker

ICON = gamemap._ICON
SIZE = 1000


class World:
    """An area with walls and three remnants."""

    def __init__(self, seed):
        rng = np.random.default_rng(seed)
        self.walls = np.zeros((SIZE, SIZE), np.uint8)
        for y in range(100, SIZE - 60, 110):
            for x in range(100, SIZE - 60, 110):
                angles = np.sort(rng.uniform(0, 2 * np.pi, 7))
                reach = rng.uniform(15, 52, 7)
                corners = np.stack([x + reach * np.cos(angles), y + reach * np.sin(angles)], 1).astype(np.int32)
                cv2.polylines(self.walls, [corners], bool(rng.integers(2)), 255, 1, cv2.LINE_AA)
        small = rng.integers(20, 110, (150, 150, 1), np.uint8)
        ground = cv2.resize(small, (3000, 3000), interpolation=cv2.INTER_CUBIC)[:, :, None]
        self.ground = np.clip(ground * np.array([.55, .7, 1]), 0, 255).astype(np.uint8)
        self.remnants = [np.array(p, float) for p in ((430, 480), (500, 470), (560, 540))]

    def look(self, at, zoom=1.0, known=None, map_there=True, aside=0):
        """The part of the screen around a player who stands at `at` on the map."""
        x, y = (np.array(at) * 13 % 2300).astype(int)
        image = self.ground[y:y + HIGH, x:x + WIDE].copy()
        if not map_there:
            return image
        move = np.float32([[zoom, 0, LEFT + aside - at[0] * zoom], [0, zoom, UP - at[1] * zoom]])
        walls = self.walls if known is None else self.walls * known
        line = cv2.warpAffine(walls, move, (WIDE, HIGH), flags=cv2.INTER_LINEAR)[:, :, None] / 255 * .8
        image = (image * (1 - line) + np.array([170, 126, 128]) * line).astype(np.uint8)
        for remnant in self.remnants:
            px, py = np.round((remnant - at) * zoom + HERE + (aside, 0)).astype(int) - 6
            if 0 <= px < WIDE - 13 and 0 <= py < HIGH - 13 and np.hypot(*(remnant - at)) < 200:
                image[py:py + 13, px:px + 13] = ICON
        cv2.circle(image, (LEFT + aside, UP), 3, (40, 130, 240), -1)
        return image


WORLD = World(1)
START, FIRST = (400, 420), (428, 474)       # FIRST is beside the first remnant


class Player:
    def __init__(self, world=WORLD, at=START, **more):
        self.world, self.at, self.more = world, np.array(at, float), more
        self.f, self.clock = Follower(), 100.0

    def see(self, still=False, **more):
        self.clock += .08
        return self.f.see(self.world.look(self.at, **{**self.more, **more}), self.clock, still=still)

    def walk(self, *to, step=2.5):
        for goal in to:
            way = np.array(goal, float) - self.at
            start, steps = self.at.copy(), max(1, int(np.hypot(*way) / step))
            for i in range(1, steps + 1):
                self.at = start + way * i / steps
                found = self.see()
        return found

    def error(self, id, remnant=0):
        """How far a mark is from its remnant's icon."""
        zoom = self.more.get("zoom", 1)
        right = (self.world.remnants[remnant] - self.at) * zoom + HERE
        return np.hypot(*(self.f.marks()[id] - right))


@pytest.fixture(scope="module")
def spot():
    """The spot of the first remnant, as one player's tracker sends it."""
    p = Player()
    p.walk((440, 440), FIRST)
    p.f.pick("a", p.clock)
    return p.f.spot("a")


def test_mark_stays_on_its_remnant():
    p = Player()
    assert p.walk((440, 440), FIRST)
    p.f.pick("a", p.clock)
    assert p.error("a") < 1.5
    for goal in ((520, 560), (640, 600), (430, 640), (430, 500)):
        assert p.walk(goal)
        assert p.error("a") < 1.5


def test_elsewhere():
    p = Player()
    p.walk((440, 440), FIRST)
    assert p.f.elsewhere(p.clock) == set()
    p.f.pick("a", p.clock)
    assert p.f.elsewhere(p.clock) == set()
    p.walk((498, 464))                      # beside the second remnant
    assert p.f.elsewhere(p.clock) == {"a"}
    p.see(still=True)
    opened = p.clock
    assert p.f.elsewhere(opened + 60) == {"a"}      # the panel can stay open for long
    p.walk(FIRST)
    assert p.f.elsewhere(p.clock) == set()
    assert p.f.elsewhere(p.clock + 60) == set()     # not known any more


def test_closed_map_shows_nothing_and_comes_back():
    p = Player()
    p.walk((440, 440), FIRST)
    p.f.pick("a", p.clock)
    for _ in range(20):
        p.at += 4
        assert not p.see(map_there=False)
    assert p.f.marks() == {}
    for _ in range(12):
        p.see()
    assert p.error("a") < 1.5


def test_another_area_and_back():
    p = Player()
    p.walk((440, 440), FIRST)
    p.f.pick("a", p.clock)
    p.world, before = World(2), p.at
    p.at = np.array([600., 600.])
    p.walk((680, 640), (600, 700))
    assert p.f.marks() == {}
    p.world, p.at = WORLD, before
    p.walk((440, 500))
    assert p.error("a") < 1.5


def test_panel_that_moves_the_map_aside():
    p = Player()
    p.walk((440, 440), FIRST)
    p.see(aside=150)                        # the panel is open, but wasn't noticed yet
    for _ in range(10):
        p.see(aside=150, still=True)
    p.f.pick("a", p.clock)
    for _ in range(15):
        p.see()
    assert p.error("a") < 3


def test_no_mark_without_a_map():
    p = Player(map_there=False)
    p.walk((440, 440), FIRST)
    p.f.pick("a", p.clock)
    p.walk((520, 520))
    assert p.f.marks() == {} and p.f.spot("a") is None


def find(player, spots):
    for _ in range(40):
        player.f.look_for(spots)


@pytest.mark.parametrize("zoom", [1, .8, 1.3])
def test_other_players_mark(spot, zoom):
    assert len(spot) <= gamemap.SPOT_LONGEST
    known = np.ones((SIZE, SIZE), np.uint8)
    known[:, :400] = 0                      # this player hasn't seen that side yet
    p = Player(at=(620, 600), zoom=zoom, known=known)
    p.walk((560, 560), (600, 500))
    find(p, {"a": spot})
    assert p.error("a") < 3


def test_other_players_mark_only_where_it_belongs(spot):
    p = Player(World(3), at=(620, 600))
    p.walk((560, 560), (600, 500))
    find(p, {"a": spot, "b": "nonsense"})
    assert p.f.marks() == {}


def test_reads_only_real_spots(spot):
    assert read_spot(spot).shape[0] % 2 and set(np.unique(read_spot(spot))) == {0, 255}
    bomb = base64.b64encode(zlib.compress(bytes(50_000_000))).decode()
    for bad in ("", "é", "AAAA", bomb, spot[:40], base64.b64encode(zlib.compress(b"abc")).decode()):
        assert read_spot(bad) is None


def test_covered_places_are_not_part_of_the_map():
    """The marks themselves are in the screenshots, one step late. They must not hold the map back."""
    p = Player()
    p.walk((440, 440), FIRST)
    p.f.pick("a", p.clock)
    x, y = p.f.marks()["a"]
    for _ in range(40):
        p.at, p.clock = p.at + (1.5, 1), p.clock + .08
        image = p.world.look(p.at)
        box = int(x) - 9, int(y) - 9, int(x) + 80, int(y) + 9
        cv2.rectangle(image, box[:2], box[2:], (255, 155, 199), 2)
        p.f.see(image, p.clock, [(box[0], box[1], box[2] + 1, box[3] + 1)])
        x, y = p.f.marks()["a"]
    assert p.error("a") < 1.5


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setattr(overlay.threading.Thread, "start", lambda self: None)
    game = FakeGame({"left": 10, "top": 20, "width": 1280, "height": 720})
    t = Tracker(tmp_path)
    try:
        o = overlay.Overlay(t, game)
    except tk.TclError:
        pytest.skip("needs a screen")
    o.area = game.where
    yield o
    o.root.destroy()


def test_watching_the_screen(window, monkeypatch):
    """From a click in the panel to a ring on the screen, and a spot for the party."""
    clock = [100.0]
    monkeypatch.setattr("marks.time.monotonic", lambda: clock[0])
    watch, t = window.map, window.tracker
    at = np.array(START, float)
    asked = []

    def look(step=(0, 0)):
        at[:] += step
        clock[0] += .08

        def grab(area):
            asked.append(area)
            return WORLD.look(at)
        return watch.look(grab)

    for goal in ((440, 440), FIRST):
        way = (np.array(goal) - at) / 12
        for _ in range(12):
            look(way)
    left, top, right, bottom = view(1280, 720)
    assert asked[0] == {"left": left + 10, "top": top + 20, "width": right - left, "height": bottom - top}
    t.choices = [{"id": "a", "carried": ["=Bond", "=Wisdom"], "reward": None}]
    watch.picked.append("a")
    for _ in range(6):
        assert look((2, 1))
    x, y = watch.places["a"]
    assert np.hypot(*(np.array([x - left - 10, y - top - 20]) - (WORLD.remnants[0] - at + HERE))) < 1.5
    assert t.choices[0]["spot"]
    window._tick()
    mark = window.marks.marks["a"]
    assert [w for w, _ in mark.drawn[0]] == ["Bond", "Wisdom"]
    assert abs(mark.at[0] + mark.ring[0] - x) <= 1 and abs(mark.at[1] + mark.ring[1] - y) <= 1
    assert mark.box in watch.covers
    t.reset()
    look()
    window._tick()
    assert window.marks.marks == {} and mark.at is None
    window.prices.set("on_map", False)
    assert not look()


def press(window, *keys):
    window.game.keys = set(keys)
    window._tick()
    window._tick()
    window.game.keys = set()
    window._tick()


def test_button_and_key_hide_and_show_the_marks(window):
    window.tracker.choices = [{"id": "a", "carried": ["=Bond"], "reward": None}]
    window.map.places = {"a": (600, 400)}
    window._tick()
    assert window.marks.marks and window.marks_button["text"] == "Hide marks"
    window._toggle_marks()
    window._tick()
    assert not window.marks.marks and window.marks_button["text"] == "Show marks"
    assert window.map.wanted()              # the map is still followed, so new picks get a place
    window.shortcut.keys = [overlay.CTRL, ord("K")]
    press(window, ord("K"))
    assert not window.marks.marks
    press(window, overlay.CTRL, ord("K"))
    assert window.marks.marks
    window.game.where = None                # another program is in front
    press(window, overlay.CTRL, ord("K"))
    assert window._marks_shown()


def test_choosing_a_key(window):
    game, shortcut = window.game, window.shortcut

    def children(w):
        return [w, *(x for c in w.winfo_children() for x in children(c))]

    def chosen(*keys):
        game.keys = {0x0D}                  # was down before
        button.event_generate("<Button-1>")
        window.root.update()
        assert button["text"].startswith("Press a key")
        game.keys = set(keys)
        for _ in range(100):
            window.root.update()
            window._tick()
            if shortcut.before is None:
                break
            window.root.after(5)
        return button["text"]

    window._open_settings()
    window.root.update()
    button = next(w for w in children(window.settings) if w.winfo_class() == "Label" and w["text"] == "None")
    assert chosen(overlay.SHIFT, ord("K")) == "Shift + K"
    assert window.prices.settings["marks_key"] == [overlay.SHIFT, ord("K")]
    assert window._marks_shown()            # choosing it is not using it
    assert chosen(overlay.ESCAPE) == "Shift + K"
    assert overlay.Prices(window.tracker.folder).settings["marks_key"] == [overlay.SHIFT, ord("K")]
    button.event_generate("<Button-1>")
    window.settings.destroy()               # closed while waiting for a key
    assert shortcut.before is None


@pytest.mark.skipif(overlay.sys.platform != "win32", reason="asks Windows")
def test_names_of_keys():
    game = overlay.Game()
    assert [game.key_name(k) for k in (0x77, ord("K"), 5, 0x2D)] == ["F8", "K", "Mouse 4", "Insert"]
    assert game.is_down(0x77) is False


def test_same_size_at_any_resolution():
    for width, height in ((1280, 720), (1920, 1080), (3840, 1600), (2560, 1440)):
        left, top, right, bottom = view(width, height)
        assert 0 <= left and 0 <= top and right <= width and bottom <= height
        assert shrink(np.zeros((bottom - top, right - left, 3), np.uint8)).shape == (HIGH, WIDE, 3)


PAUSED = cv2.imread(str(Path(__file__).parent / "paused.png"))


def with_menu(image):
    image = image.copy()
    image[90:330, LEFT - 80:LEFT + 80] = PAUSED[:, LEFT - 80:LEFT + 80]
    return image


def test_game_menu():
    image = WORLD.look(START)
    assert not gamemap.paused(image) and gamemap.paused(with_menu(image))
    covered = with_menu(image)
    covered[90:200] = 0                     # the mouse, or a name on the screen
    assert gamemap.paused(covered)


def test_menu_hides_the_marks(window, monkeypatch):
    clock, at = [100.0], np.array(START, float)
    monkeypatch.setattr("marks.time.monotonic", lambda: clock[0])
    watch, t = window.map, window.tracker

    def look(step=(0, 0), menu=False, times=1):
        for _ in range(times):
            at[:] += step
            clock[0] += .08
            found = watch.look(lambda area: with_menu(WORLD.look(at)) if menu else WORLD.look(at))
            window._tick()
        return found, bool(window.marks.marks)

    look((2.5, 3), times=18)
    t.choices = [{"id": "a", "carried": ["=Bond"], "reward": None}]
    watch.picked.append("a")
    look()
    assert look() == (True, True)
    known = watch.follower.area.steps
    assert look(menu=True, times=40) == (True, False)
    assert watch.follower.area.steps == known and "map" not in window.status["text"]
    assert look() == (True, True)


def test_says_why_there_are_no_marks(window, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr("overlay.time.monotonic", lambda: clock[0])

    def text():
        window._tick()
        before = window.status["text"]
        clock[0] += 3
        window._tick()
        assert "map" not in before or before == window.status["text"]
        return window.status["text"]
    assert "map" not in text().lower()          # nothing to mark
    window.tracker.choices = [{"id": "a", "carried": ["=Bond"], "reward": None}]
    assert "Map not found yet" in text()
    window.map.follower.area = object()
    assert "Nothing picked or placed here" in text()
    window.map.places = {"a": (600, 400)}
    assert "map" not in text().lower()
    window._toggle_marks()
    assert "click Show marks" in text()
    window.prices.set("on_map", False)
    assert "map" not in text().lower()

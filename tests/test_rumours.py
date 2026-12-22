from pathlib import Path

import cv2
import numpy as np
import pytest

from test_overlay import screen     # also makes the tracker's modules importable
from test_traverse import window    # noqa: F401, a fixture
import rumours
from rumours import COLORS, RANK, RANKS, SIZES, TRIES, Rumours, rank_of

BOX = cv2.imread(str(Path(__file__).with_name("rumours.png")))
AT = 301, 203
LOOKS = len(SIZES) // TRIES + 1     # enough to try every size


def look(frame, box=None):
    box = box or Rumours()
    for _ in range(LOOKS):
        if found := box.see(frame):
            return found
    return []


@pytest.mark.parametrize("scale,size", [
    (1, (1440, 2560)), (.75, (1080, 1920)), (1.5, (2160, 3840)), (1, (1440, 3440)), (.5, (720, 1280)),
    (.62, (1440, 2560)), (.8, (1440, 2560)), (.9, (1440, 2560)), (1.13, (1440, 2560)), (1.35, (1440, 2560))])
def test_ranks_the_rumours_at_any_size(scale, size):
    found = look(screen(scale, size, AT, BOX))
    assert [rank for *_, rank in found] == ["B", "A", "B"]
    for (x, y, _), line in zip(found, (219, 280, 341)):
        assert abs(x - AT[0] - 75 * scale) < 4 and abs(y - AT[1] - line * scale) < 4


@pytest.mark.parametrize("name", ["reference", "short", "long", "traverse"])
def test_nothing_on_other_panels(name):
    assert look(screen(panel=cv2.imread(str(Path(__file__).with_name(f"{name}.png"))))) == []


def test_fewer_rumours():
    box = np.vstack([BOX[:246], BOX[370:]])
    assert [rank for *_, rank in look(screen(at=AT, panel=box))] == ["B"]


def test_moves_with_the_box_without_reading_again(monkeypatch):
    box = Rumours()
    x, y, _ = look(screen(at=AT, panel=BOX), box)[0]
    monkeypatch.setattr(rumours, "read_line", lambda image: pytest.fail("read again"))
    a, b, rank = box.see(screen(at=(AT[0] + 200, AT[1] + 90), panel=BOX))[0]
    assert (round(a - x), round(b - y), rank) == (200, 90, "B")


def test_reads_again_when_a_rumour_changes():
    box = Rumours()
    look(screen(at=AT, panel=BOX), box)
    other = BOX.copy()
    other[190:246], other[250:306] = BOX[250:306], BOX[190:246]
    assert [rank for *_, rank in box.see(screen(at=AT, panel=other))] == ["A", "B", "B"]


def test_a_bad_reading_is_not_kept(monkeypatch):
    box, frame = Rumours(), screen(at=AT, panel=BOX)
    with monkeypatch.context() as m:
        m.setattr(rumours, "read_line", lambda image: "Smething else")
        assert [rank for *_, rank in look(frame, box)] == ["?"] * 3
    assert [rank for *_, rank in box.see(frame)] == ["B", "A", "B"]


def test_every_rumour_has_its_rank():
    assert sum(map(len, RANKS.values())) == 20
    for rank, texts in RANKS.items():
        assert rank in COLORS
        for text in texts:
            assert rank_of(text) == rank
            assert rank_of(text.replace("i", "l", 1).rstrip(".")) == rank       # read a bit wrong


def test_text_that_is_no_known_rumour():
    assert rank_of("A brand new rumour...") == "?"
    assert rank_of("..") is None


def test_ranks_on_the_screen(window):
    frame = screen(at=AT, panel=BOX)
    window.frame = frame
    window.rumours.found = look(frame, window.rumours.rumours)
    window._tick()
    window.root.update()
    ranks = window.ranks
    texts = [ranks.canvas.itemcget(i, "text") for i in ranks.canvas.find_all() if ranks.canvas.type(i) == "text"]
    assert texts == ["B", "A", "B"]
    assert abs(ranks.window.winfo_x() - (30 + AT[0] + 270 + RANK - 22)) <= 1
    # The ranks are in the next screenshot too, and must not change what is read.
    left, top = ranks.window.winfo_x() - 30, ranks.window.winfo_y() - 20
    frame[top:top + 166, left:left + 44] = 255
    assert [rank for *_, rank in look(frame)] == ["B", "A", "B"]
    window.rumours.found = []
    window._tick()
    window.root.update()
    assert ranks.window.winfo_x() < -10000


def test_can_be_turned_off(window):
    assert window.rumours.wanted()
    window.prices.set("rumours", False)
    assert not window.rumours.wanted()

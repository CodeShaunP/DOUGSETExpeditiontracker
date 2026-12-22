import tkinter as tk
from pathlib import Path

import cv2
import numpy as np
import pytest

from test_overlay import REF, SHORT, screen     # also makes the tracker's modules importable
import overlay
from tracker import Tracker
from traverse import around, on_button

MAP = cv2.imread(str(Path(__file__).with_name("traverse.png")))      # the lower half of a map's window
WORD = 339, 132      # middle of the button in it


def clicked(frame, x, y):
    left, top, right, bottom = around(x, y, frame.shape[1], frame.shape[0])
    return on_button(frame[top:bottom, left:right], x - left, y - top, frame.shape[0])


def shown(panel=MAP, scale=1.0, size=(1440, 2560), dx=0, dy=0):
    x, y = (round(100 + (WORD[0] + dx) * scale), round(60 + (WORD[1] + dy) * scale))
    return screen(scale, size, panel=panel), x, y


@pytest.mark.parametrize("scale,size", [
    (1, (1440, 2560)), (.75, (1080, 1920)), (1.5, (2160, 3840)), (1, (1440, 3440)), (.5, (720, 1280)),
    (.8, (1440, 2560)), (.89, (1440, 2560)), (1.12, (1440, 2560)), (1.3, (1440, 2560))])
@pytest.mark.parametrize("dx,dy", [(0, 0), (-90, -22), (90, 22)])
def test_finds_the_button_at_any_size(scale, size, dx, dy):
    assert clicked(*shown(scale=scale, size=size, dx=dx, dy=dy))


@pytest.mark.parametrize("dx,dy", [(0, -80), (-150, 0), (150, 0), (0, 45), (-100, -100)])
def test_clicks_beside_the_button(dx, dy):
    assert not clicked(*shown(dx=dx, dy=dy))


@pytest.mark.parametrize("gain,shift", [(1.1, 0), (.85, 0), (.8, 40)])
def test_button_under_the_mouse_may_be_lighter_or_darker(gain, shift):
    assert clicked(*shown(cv2.convertScaleAbs(MAP, alpha=gain, beta=shift)))


def test_grey_or_dim_button_does_not_count():
    grey = cv2.cvtColor(cv2.cvtColor(MAP, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    assert not clicked(*shown(grey))
    assert not clicked(*shown(cv2.convertScaleAbs(MAP, alpha=.5)))


@pytest.mark.parametrize("word", ["", "ACTIVATE", "TRAVEL", "REVERSE", "TRADE"])
def test_other_words_on_the_same_button(word):
    panel = MAP.copy()
    panel[118:148, 270:410] = panel[118:148, 262:264].mean(axis=1, keepdims=True).astype(np.uint8)
    (w, _), _ = cv2.getTextSize(word, cv2.FONT_HERSHEY_COMPLEX, .75, 2)
    cv2.putText(panel, word, (WORD[0] - w // 2, 141), cv2.FONT_HERSHEY_COMPLEX, .75, (160, 226, 232), 2)
    assert not clicked(*shown(panel))


def test_never_in_the_combinations_panel():
    for panel in (REF, SHORT):
        frame = screen(panel=panel)
        for y in range(80, 900, 60):
            for x in range(110, 900, 90):
                assert not clicked(frame, x, y)


class FakeGame:
    def __init__(self, area):
        self.at, self.where = None, area
        self.keys = set()           # held down

    def area(self):
        return self.where

    def clicked(self):
        at, self.at = self.at, None
        return at

    def keep_focus(self, *_, **__):
        pass

    def is_down(self, key):
        return key in self.keys

    def key_name(self, key):
        return chr(key)


@pytest.fixture
def window(tmp_path, monkeypatch):
    """The real window with a game screen that a test can change."""
    monkeypatch.setattr(overlay.threading.Thread, "start", lambda self: None)
    game = FakeGame({"left": 30, "top": 20, "width": 2560, "height": 1440})
    t = Tracker(tmp_path)
    t.choices = [{"id": "a", "carried": [], "reward": "none.png", "loot": ""}]
    try:
        o = overlay.Overlay(t, game)
    except tk.TclError:
        pytest.skip("needs a screen")
    o.area = game.where

    def click(frame, x, y):
        monkeypatch.setattr(o, "_grab_screen", lambda a: frame[
            a["top"] - 20:a["top"] - 20 + a["height"], a["left"] - 30:a["left"] - 30 + a["width"]])
        game.at = x + 30, y + 20
        o._tick()
    o.click_on = click
    yield o
    o.root.destroy()


def test_traverse_starts_a_new_expedition(window):
    frame, x, y = shown()
    window.click_on(frame, x, y - 90)
    assert len(window.tracker.choices) == 1
    window.click_on(frame, x, y)
    assert window.tracker.choices == [] and "new expedition" in window.status["text"]


def test_button_that_looks_different_while_pressed(window):
    frame, x, y = shown()
    blank = np.zeros_like(frame)
    window.click_on(blank, x, y)
    assert len(window.tracker.choices) == 1
    window.frame = frame            # what the last scan saw, just before the click
    window.click_on(blank, x, y)
    assert window.tracker.choices == []


def test_failed_screenshot_keeps_the_list(window, monkeypatch):
    def fail(area):
        raise OSError("no screen")
    monkeypatch.setattr(window, "_grab_screen", fail)
    assert window._traverses(500, 500, window.area) is False

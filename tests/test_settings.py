"""What the window remembers and lets you choose."""
import time
import tkinter as tk

import pytest

import test_overlay     # makes the tracker's modules importable
from overlay import Overlay
from prices import Prices
from tracker import Tracker


@pytest.fixture
def start(tmp_path):
    """Starts the tracker, closing the one before."""
    try:
        tk.Tk().destroy()
    except tk.TclError:
        pytest.skip("needs a screen")
    open_ = []

    def start():
        while open_:
            open_.pop().root.destroy()
        open_.append(Overlay(Tracker(tmp_path), relay="http://127.0.0.1:9"))
        settle(open_[0])
        return open_[0]
    yield start
    for overlay in open_:
        overlay.root.destroy()


def settle(overlay, seconds=.4):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        overlay.root.update()
        time.sleep(.01)


def find(parent, text):
    for child in parent.winfo_children():
        if "text" in child.keys() and child["text"] == text:
            return child
        if found := find(child, text):
            return found


def place(overlay):
    return overlay.root.winfo_x(), overlay.root.winfo_y()


def test_window_opens_where_it_was(start, tmp_path):
    overlay = start()
    assert place(overlay) == (40, 120) and overlay.table.winfo_manager()
    title = find(overlay.root, "Carried runes")
    title.event_generate("<Button-1>", x=5, y=5, rootx=100, rooty=130)
    title.event_generate("<B1-Motion>", x=5, y=5, rootx=170, rooty=100)
    settle(overlay)
    title.event_generate("<ButtonRelease-1>", x=5, y=5, rootx=170, rooty=100)
    overlay._toggle_table()
    overlay = start()
    assert place(overlay) == (110, 90)
    assert not overlay.table.winfo_manager() and overlay.toggle["text"] == "Show table"
    overlay._toggle_table()
    for bad in ([90000, 100], [-5000, 100], "x", [1], [None, 2]):        # a screen that is gone, or a broken file
        Prices(tmp_path).set("place", bad)
        overlay = start()
        assert place(overlay) == (40, 120)
    overlay.prices.set("table", True)
    assert start().table.winfo_manager()


def test_choosing_the_warnings(start):
    overlay = start()
    assert overlay.tracker.warn == {"Bloodletting"}
    overlay._open_settings()
    assert find(overlay.settings, "Bloodletting")
    find(overlay.settings, "Change").event_generate("<Button-1>")
    settle(overlay)
    find(overlay.settings, "Moon").invoke()
    assert overlay.tracker.warn == {"Bloodletting", "Moon"} and find(overlay.settings, "Bloodletting, Moon")
    overlay = start()
    assert overlay.tracker.warn == {"Bloodletting", "Moon"}
    overlay._open_settings()
    overlay.tracker.party_warn = {"Rage"}
    settle(overlay)
    assert find(overlay.settings, "The party's host also warns about: Rage")
    overlay.prices.set("warn", [])
    assert start().tracker.warn == set()


def test_warnings_from_the_party_and_from_here(start):
    overlay = start()
    overlay._warn(["Rage"], "picked in your party")
    overlay._warn([], "in your choice")
    assert overlay.warned[0] == "⚠ Rage rune picked in your party!"
    overlay._warn(["Moon", "Rage"], "in your choice")
    assert overlay.warned[0] == "⚠ Moon and Rage runes in your choice!"
    overlay._warn([], "in your choice")
    assert overlay.warned[0] is None

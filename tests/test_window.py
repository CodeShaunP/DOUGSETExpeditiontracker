import ctypes
import sys
import time
import tkinter as tk

import pytest

from overlay import Overlay
from tracker import Tracker

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="about Windows and its taskbar")


@pytest.fixture
def overlay(tmp_path):
    overlay = Overlay(Tracker(tmp_path))
    yield overlay
    try:
        overlay.root.destroy()
    except tk.TclError:
        pass                # closed by the test


def settle(overlay, seconds=.5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        overlay.root.update()
        time.sleep(.01)


def click_on_taskbar(window):
    user = ctypes.windll.user32
    hwnd = user.GetAncestor(window.winfo_id(), 2)
    assert user.IsIconic(hwnd) and user.IsWindowVisible(hwnd)       # this is what the taskbar lists
    assert not user.GetWindowLongW(hwnd, -20) & 0x80                # TOOLWINDOW would keep it off
    user.ShowWindow(hwnd, 9)


def test_minimizing(overlay):
    root = overlay.root
    root.geometry("+130+90")
    overlay._toggle_reasons()
    overlay._open_settings()
    settle(overlay)
    windows = root, overlay.reasons
    places = [(w.winfo_x(), w.winfo_y()) for w in windows]
    assert places[0] == (130, 90)
    assert overlay.taskbar.state() == "withdrawn"
    for _ in range(2):
        overlay._minimize()
        overlay._minimize()         # a double click
        settle(overlay)
        assert overlay.taskbar.state() == "iconic"
        assert all(w.winfo_x() < -10000 for w in windows)
        assert overlay.settings.state() == "withdrawn"
        overlay.tracker.changed = True      # the list is still drawn
        settle(overlay)
        assert root.winfo_x() < -10000

        click_on_taskbar(overlay.taskbar)
        settle(overlay)
        assert overlay.taskbar.state() == "withdrawn"
        assert [(w.winfo_x(), w.winfo_y()) for w in windows] == places
        assert overlay.settings.state() == "normal"


def test_minimizing_leaves_the_focus_alone(overlay):
    settle(overlay)
    front = ctypes.windll.user32.GetForegroundWindow()
    overlay._minimize()
    settle(overlay)
    assert ctypes.windll.user32.GetForegroundWindow() == front


def test_closing_from_the_taskbar(overlay):
    overlay._minimize()
    settle(overlay)
    overlay.taskbar.tk.call(*overlay.taskbar.tk.splitlist(overlay.taskbar.protocol("WM_DELETE_WINDOW")))
    with pytest.raises(tk.TclError):
        overlay.root.state()

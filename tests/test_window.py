import ctypes
import subprocess
import sys
import time
import tkinter as tk

import pytest

from overlay import Game, Overlay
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


def find(parent, text):
    for child in parent.winfo_children():
        if "text" in child.keys() and child["text"] == text:
            return child
        if found := find(child, text):
            return found


def click(overlay, widget):
    """With the real mouse."""
    user = ctypes.windll.user32
    user.SetCursorPos(widget.winfo_rootx() + widget.winfo_width() // 2, widget.winfo_rooty() + widget.winfo_height() // 2)
    settle(overlay, .3)
    user.mouse_event(2, 0, 0, 0, 0)
    settle(overlay, .1)
    user.mouse_event(4, 0, 0, 0, 0)
    settle(overlay)


@pytest.mark.parametrize("name,button", [("settings", "Settings"), ("party_window", "Party")])
def test_first_click_in_a_new_window(tmp_path, name, button):
    """It was lost, and brought the tracker's own window to the front."""
    game = Game()
    overlay = Overlay(Tracker(tmp_path), game, relay="http://127.0.0.1:9")
    other = subprocess.Popen([sys.executable, "-c", "import tkinter as tk; r = tk.Tk(); r.title('Another program'); "
                              "r.geometry('300x200+800+500'); r.after(200, r.focus_force); r.mainloop()"])
    try:
        settle(overlay, 3)                  # like the game, it is in front when the button is clicked
        click(overlay, find(overlay.root, button))
        window = getattr(overlay, name)
        user = ctypes.windll.user32
        user.GetForegroundWindow.restype = user.GetAncestor.restype = ctypes.c_void_p
        front = lambda: user.GetForegroundWindow() == user.GetAncestor(ctypes.c_void_p(window.winfo_id()), 2)
        assert front()
        clicked = []
        button = tk.Button(window, text="Here", command=lambda: clicked.append(1))
        button.pack()
        settle(overlay)
        click(overlay, button)
        assert clicked == [1] and front()
    finally:
        other.kill()
        overlay.root.destroy()

import sys
import time
import tkinter as tk
from pathlib import Path

import cv2
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
from banner import Banner
from tracker import Tracker

REF = cv2.imread(str(Path(__file__).with_name("reference.png")))
SHORT = cv2.imread(str(Path(__file__).with_name("short.png")))


def pick(tracker, image, y):
    tracker.detector.search(image)
    tracker.scan(image, 1)
    return tracker.click(600, y, 1)


def test_warns_about_bloodletting_carried_or_not(tmp_path):
    t = Tracker(tmp_path)
    first = pick(t, REF, 250)
    assert [t.name(r) for r in first["carried"]] == ["Bloodletting"] and t.unwanted(first) == ["Bloodletting"]
    second = t.click(600, 360, 2)
    assert [t.name(r) for r in second["carried"]] == ["Momentum"] and t.unwanted(second) == ["Bloodletting"]
    assert Tracker(tmp_path).unwanted(t.choices[0]) == ["Bloodletting"]        # also after a restart


def test_no_warning_for_other_combinations(tmp_path):
    t = Tracker(tmp_path)
    assert t.unwanted(pick(t, SHORT, 250)) == []


def test_choices_without_all_their_runes(tmp_path):
    """From a party member, or saved by an older version."""
    t = Tracker(tmp_path)
    assert t.unwanted({"carried": ["=bloodletting rune", "="]}) == ["Bloodletting"]
    assert t.unwanted({"carried": ["=Moon"]}) == []


def test_warning_on_the_game():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("needs a screen")
    try:
        banner = Banner(root)
        area = {"left": 100, "top": 50, "width": 800, "height": 600}

        def place():
            for _ in range(20):
                root.update()
                time.sleep(.01)
            return banner.window.winfo_x(), banner.window.winfo_y(), banner.window.winfo_width()

        assert place()[0] < -10000
        banner.show("Careful", area)
        x, y, width = place()
        assert y == 68 and abs(x + width / 2 - 500) <= 2
        for text, where in ((None, area), ("Careful", None)):
            banner.show("Careful", area)
            banner.show(text, where)
            assert place()[0] < -10000
    finally:
        root.destroy()

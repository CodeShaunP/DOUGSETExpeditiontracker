import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
from screen import screenshots


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows has this flag")
def test_screenshots_leave_the_cursor_alone(monkeypatch):
    """Fails if a new mss asks for see-through windows in another way: that makes the cursor flicker."""
    with screenshots() as screen:
        gdi = getattr(screen, "_impl", screen).gdi32
        flags, copy = [], gdi.BitBlt

        class Spy:
            def __getattr__(self, name):
                return getattr(gdi, name)

            def BitBlt(self, *args):
                flags.append(args[-1])
                return copy(*args)

        monkeypatch.setattr(getattr(screen, "_impl", screen), "gdi32", Spy())
        shot = screen.grab({"left": 0, "top": 0, "width": 40, "height": 30})
    assert (shot.width, shot.height) == (40, 30)
    assert flags == [0x00CC0020]        # SRCCOPY and nothing else

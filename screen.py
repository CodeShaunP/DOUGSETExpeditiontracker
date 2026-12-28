"""Screenshots, without making the mouse cursor flicker."""
import sys

import mss


def screenshots():
    """What takes screenshots, for the thread that calls this. Use it with `with`, or keep it."""
    if sys.platform == "win32":
        # mss asks Windows to include see-through windows (CAPTUREBLT). Windows hides the cursor for a moment
        # each time for that, and the only such windows here are this program's own.
        try:
            from mss.windows import gdi as module
        except ImportError:                     # before mss 10.2
            from mss import windows as module
        module.CAPTUREBLT = 0
    return mss.MSS() if hasattr(mss, "MSS") else mss.mss()

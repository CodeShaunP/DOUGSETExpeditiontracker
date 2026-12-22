"""Installs the built installer on this Windows machine, uses the program, and updates it.

python packaging/check_installed.py dist/ExpeditionTrackerSetup.exe path/to/update_probe.exe
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

NAME = "Expedition Tracker.exe"
setup, probe = (str(Path(p).resolve()) for p in sys.argv[1:3])
# A name like this in the path is what a user called Zoë has.
place = Path(tempfile.mkdtemp()) / "Zoë"
app = place / "Expedition Tracker"
data = Path(os.environ["LOCALAPPDATA"]) / "Expedition Tracker"


def wait(what, test, seconds=120):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if found := test():
            print("ok:", what, flush=True)
            return found
        time.sleep(0.5)
    for log in (data / "log.txt", place / "data" / "log.txt"):
        if log.exists():
            print(log, log.read_text("utf-8"), sep="\n")
    sys.exit(f"FAILED: {what}")


def running():
    out = subprocess.run(["tasklist", "/fi", f"imagename eq {NAME}", "/fo", "csv", "/nh"],
                         capture_output=True, text=True).stdout
    return {line.split('","')[1] for line in out.splitlines() if line.startswith('"')}


def stop():
    subprocess.run(["taskkill", "/f", "/im", NAME], capture_output=True)
    wait("the program stopped", lambda: not running())


subprocess.run([setup, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/DIR={app}"], check=True, timeout=300)
wait("the installer starts the program", running)
stop()

# Reads a panel: the rune pictures, the text recognition and its models, and the window.
(place / "data").mkdir()
subprocess.Popen([app / NAME, "--image", "tests/short.png", "--data", place / "data"])


def first_choice():
    try:
        return json.loads((place / "data" / "state.json").read_text("utf-8"))["choices"][0].get("loot")
    except (OSError, ValueError, IndexError):
        return None


loot = wait("the program reads a panel", first_choice)
if loot != "1x Ancient Rune of Control":
    sys.exit(f"FAILED: it read {loot!r}")
stop()

# An update while the program runs, with a list to keep.
kept = {"names": {"rune001": "Kept"}, "choices": []}
data.mkdir(exist_ok=True)
(data / "state.json").write_text(json.dumps(kept), "utf-8")
stale = app / "_internal" / "stale.txt"
stale.write_text("from the old version")
subprocess.Popen([app / NAME])
old = wait("the program runs", running)
time.sleep(10)
if running() != old:
    sys.exit("FAILED: the program didn't keep running")
subprocess.run([probe, setup], check=True, timeout=60)
wait("the update replaced the files", lambda: not stale.exists())
wait("the updated program runs", lambda: running() - old and not running() & old)
time.sleep(10)
if not running():
    sys.exit("FAILED: the updated program didn't keep running")
if json.loads((data / "state.json").read_text("utf-8")) != kept:
    sys.exit("FAILED: the list was not kept")
log = (data / "log.txt").read_text("utf-8")
print("log:", log)
if "Traceback" in log:
    sys.exit("FAILED: there are errors in the log")
stop()
print("All good")

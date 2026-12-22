"""Looks for new releases of the installed Windows program and installs them when asked.

Only the installed program does this. A copy started with run.bat is updated with git.
"""
import hashlib
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import requests

REPO = "CodeShaunP/DOUGSETExpeditiontracker"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
SETUP = "ExpeditionTrackerSetup.exe"
HEADERS = {"User-Agent": "expedition-tracker", "Accept": "application/vnd.github+json"}
CHECK_SECONDS = 3600
VERSION = (Path(__file__).parent / "VERSION").read_text("utf-8").strip()
INSTALLED = getattr(sys, "frozen", False)


def _number(version):
    """"v1.10.0" as (1, 10, 0), so that it is newer than 1.9.0."""
    if not re.fullmatch(r"v?\d+(\.\d+)*", version):
        raise ValueError(f"unknown version {version}")
    return tuple(int(n) for n in version.removeprefix("v").split("."))


def start_installer(setup):
    """Runs the installer, which closes this program, replaces it and starts it again."""
    # Without the variable, the new program would take itself for a part of this one.
    subprocess.Popen([str(setup), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
                     env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})


class Updates:
    def __init__(self, folder):
        self.setup = Path(folder) / SETUP
        self.ready = None           # (version, address, sha256) of a newer release
        self.text = ""              # how the last check or update went
        self.busy = False
        self.closing = False        # the installer runs, so the window must close
        self._lock = threading.Lock()

    def loop(self):
        try:
            self.setup.unlink(missing_ok=True)      # from the last update
        except OSError:
            pass                    # that installer is still closing
        while True:
            self.check()
            time.sleep(CHECK_SECONDS)

    def check(self):
        self._run("Checking…", self._check, "Can't check for updates")

    def install(self):
        """Downloads the release that is ready and starts its installer."""
        self._run("Downloading…", self._install, "Can't update")

    def _run(self, text, work, failed):
        with self._lock:
            if self.busy or self.closing:
                return
            self.busy, self.text = True, text
        try:
            work()
        except (requests.RequestException, OSError, ValueError, KeyError, TypeError) as e:
            print(f"{failed}: {e!r}")
            self.text = f"{failed} ({type(e).__name__})"
        finally:
            self.busy = False

    def _check(self):
        answer = requests.get(LATEST, headers=HEADERS, timeout=15)
        if answer.status_code == 404:
            self.text = "No release found"
            return
        answer.raise_for_status()
        release = answer.json()
        if _number(release["tag_name"]) <= _number(VERSION):
            self.ready, self.text = None, "You have the newest version"
            return
        asset = next((a for a in release["assets"] if a["name"] == SETUP), None)
        if not asset:
            raise ValueError("the release has no installer")
        address, (kind, _, digest) = asset["browser_download_url"], (asset["digest"] or "").partition(":")
        if not address.startswith(DOWNLOADS) or kind != "sha256":
            raise ValueError("the release's installer can't be verified")
        version = release["tag_name"].removeprefix("v")
        self.ready, self.text = (version, address, digest), f"Version {version} is ready"

    def _install(self):
        if not self.ready:
            return
        _, address, digest = self.ready
        found, done = hashlib.sha256(), 0
        with requests.get(address, headers={"User-Agent": HEADERS["User-Agent"]}, timeout=30, stream=True) as answer:
            answer.raise_for_status()
            size = int(answer.headers.get("Content-Length") or 0)
            with open(self.setup, "wb") as file:
                for part in answer.iter_content(1 << 18):
                    file.write(part)
                    found.update(part)
                    done += len(part)
                    if size:
                        self.text = f"Downloading… {100 * done // size}%"
        if found.hexdigest() != digest:
            self.setup.unlink()
            raise ValueError("the download is damaged")
        self.text = "Installing…"
        start_installer(self.setup)
        self.closing = True

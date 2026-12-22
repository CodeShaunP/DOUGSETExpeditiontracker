import hashlib

import cv2
import numpy as np
import pytest
import requests

from test_overlay import SHORT      # also makes the tracker's modules importable
import updates
from pictures import read_picture, save_picture
from updates import DOWNLOADS, SETUP, Updates

FILE = b"installer" * 1000


class GitHub:
    """Stands in for GitHub and for starting the installer."""

    def __init__(self, monkeypatch):
        self.tag, self.status, self.body, self.started = "v9.0.0", 200, FILE, []
        self.asset = {"name": SETUP, "browser_download_url": DOWNLOADS + "v9.0.0/" + SETUP,
                      "digest": "sha256:" + hashlib.sha256(FILE).hexdigest()}
        monkeypatch.setattr(updates.requests, "get", self.get)
        monkeypatch.setattr(updates, "start_installer", lambda f: self.started.append(f.read_bytes()))

    def get(self, url, stream=False, **more):
        if self.status is None:
            raise requests.ConnectionError("no network")
        answer = requests.Response()
        answer.status_code, answer._content_consumed = self.status, True
        if stream:
            assert url == self.asset["browser_download_url"]
            answer.headers["Content-Length"] = str(len(self.body))
            answer.iter_content = lambda size: (self.body[i:i + 1000] for i in range(0, len(self.body), 1000))
        else:
            answer.json = lambda: {"tag_name": self.tag, "assets": [self.asset]}
        return answer


@pytest.fixture
def github(monkeypatch):
    return GitHub(monkeypatch)


@pytest.mark.parametrize("current, latest, newer", [
    ("1.9.0", "v1.10.0", True), ("1.0.0", "v1.0.0", False), ("1.1.0", "v1.0.9", False)])
def test_only_a_newer_release_is_offered(github, monkeypatch, tmp_path, current, latest, newer):
    monkeypatch.setattr(updates, "VERSION", current)
    github.tag = latest
    u = Updates(tmp_path)
    u.check()
    assert bool(u.ready) == newer
    assert u.text == (f"Version {latest[1:]} is ready" if newer else "You have the newest version")
    assert not github.started           # a check alone never installs


def test_update_runs_the_downloaded_installer(github, tmp_path):
    u = Updates(tmp_path)
    u.check()
    u.install()
    assert github.started == [FILE] and u.closing


def test_damaged_download_is_not_run(github, tmp_path):
    u = Updates(tmp_path)
    u.check()
    github.body = FILE[:-1]
    u.install()
    assert not github.started and not u.closing and not list(tmp_path.iterdir())
    assert u.ready and u.text == "Can't update (ValueError)"        # can be tried again


@pytest.mark.parametrize("change", [{"browser_download_url": "https://example.com/" + SETUP}, {"digest": None}])
def test_installer_that_cannot_be_verified_is_not_offered(github, tmp_path, change):
    github.asset.update(change)
    u = Updates(tmp_path)
    u.check()
    assert not u.ready and u.text.startswith("Can't check")


@pytest.mark.parametrize("status, text", [
    (None, "Can't check for updates (ConnectionError)"), (403, "Can't check for updates (HTTPError)"),
    (404, "No release found")])
def test_failed_check_says_so(github, tmp_path, status, text):
    github.status = status
    u = Updates(tmp_path)
    u.check()
    assert (u.ready, u.text, u.busy) == (None, text, False)


def test_window_offers_the_update_and_closes_for_it(github, monkeypatch, tmp_path):
    import tkinter as tk
    import overlay
    from tracker import Tracker
    monkeypatch.setattr(overlay, "INSTALLED", True)
    monkeypatch.setattr(overlay.threading.Thread, "start", lambda self: None)
    try:
        window = overlay.Overlay(Tracker(tmp_path))
    except tk.TclError:
        pytest.skip("no display")

    def texts(w):
        return [c["text"] for c in w.winfo_children() if "text" in c.keys()] + [
            t for c in w.winfo_children() for t in texts(c)]

    window._tick()
    assert "Update now" not in texts(window.root)
    window._open_settings()
    assert "Check for updates" in texts(window.settings)
    window.updates.check()
    window._tick()
    assert "Version 9.0.0 is ready" in texts(window.news) and "Update now" in texts(window.news)
    window.updates.install()
    window._tick()
    with pytest.raises(tk.TclError):
        window.root.winfo_exists()


def test_pictures_work_in_folders_with_accents(tmp_path):
    file = tmp_path / "Zoë Łuk" / "rune.png"
    file.parent.mkdir()
    save_picture(file, SHORT)
    assert np.array_equal(read_picture(file), SHORT)
    assert read_picture(tmp_path / "missing.png") is None
    assert read_picture(file, cv2.IMREAD_GRAYSCALE).ndim == 2

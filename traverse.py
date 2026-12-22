"""Recognizes the atlas's Traverse button, which opens a new map, under a click."""
from pathlib import Path

import cv2
import numpy as np

from pictures import read_picture

WIDTH, HEIGHT = 200, 58     # the button, in pixels of a 1440 high game
LARGEST = 1.4               # the button may be this much larger or smaller than that
SCORE = 0.8                 # the real button scores 0.9 and up, other words below 0.6
COARSE = 0.55               # enough at half size to look closer

_WORD = read_picture(Path(__file__).parent / "assets" / "traverse.png", cv2.IMREAD_GRAYSCALE)
_HALF = cv2.resize(_WORD, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
_SIZES = [1.03 ** k for k in range(-11, 12)]


def around(x, y, width, height):
    """(left, top, right, bottom) of the part of a game screen that shows all of a button clicked at x, y."""
    dx, dy = (round(side * LARGEST * height / 1440) for side in (WIDTH, HEIGHT))
    return max(0, x - dx), max(0, y - dy), min(width, x + dx), min(height, y + dy)


def on_button(picture, x, y, height):
    """Is pixel x, y of this BGR picture on a Traverse button that can be used? `height` is the game's."""
    if not picture.size:
        return False
    # Which size the word has: half size is enough to tell, and quick, as this runs on every click.
    best, size = max((_find(picture, s * 720 / height, _HALF)[0], s) for s in _SIZES)
    if best < COARSE:
        return False
    for s in (size, size / 1.015, size * 1.015, size / 1.03, size * 1.03):
        scale = s * 1440 / height
        score, (left, top), img = _find(picture, scale, _WORD)
        if score < SCORE:
            continue
        h, w = _WORD.shape
        inside = abs(x * scale - left - w / 2) <= WIDTH / 2 and abs(y * scale - top - h / 2) <= HEIGHT / 2
        return inside and _is_lit(img[top:top + h, left:left + w])
    return False


def _find(picture, scale, word):
    """(score, place, picture at that scale) of the best match."""
    img = cv2.resize(picture, None, fx=scale, fy=scale,
                     interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    if img.shape[0] < word.shape[0] or img.shape[1] < word.shape[1]:
        return -1.0, (0, 0), img
    match = cv2.matchTemplate(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), word, cv2.TM_CCOEFF_NORMED)
    _, score, _, place = cv2.minMaxLoc(match)
    return score, place, img


def _is_lit(word):
    """Bright gold letters. Grey or dim ones would be a button that does nothing."""
    light = word.max(axis=2)
    b, _, r = np.median(word[light >= np.percentile(light, 92)], axis=0)
    return r >= 165 and (r - b) / r >= 0.12

"""Teach the tracker rune names from a cropped picture of a row of runes.

python learn.py row.png Celestial Wisdom Protective

Give the names left to right, one for every rune in the picture, and quote names with
spaces. The picture must be at the size of a 2560x1440 game.
"""
import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

from detector import PITCH, SAME_RUNE, TILE, _interior, _is_tile, similarity
from tracker import KNOWN, load_known


def _frame(picture, x, y):
    """How well a tile's dark border fits here: the contrast on its weakest side."""
    v = picture[y:y + TILE, x:x + TILE].max(axis=2).astype(float)
    return min(np.median(side[5:8]) - np.median(side[:2]) for side in (v, v[::-1], v.T, v.T[::-1]))


def cut(picture, count):
    """The `count` runes of a row, left to right."""
    height, width = picture.shape[:2]
    spots = [(x, y) for y in range(height - TILE + 1)
             for x in range(width - TILE - (count - 1) * PITCH + 1)]
    spots = [(x, y) for x, y in spots if all(_is_tile(picture, x + i * PITCH, y) for i in range(count))]
    if not spots:
        raise ValueError(f"can't find a row of {count} runes")
    x, y = max(spots, key=lambda s: sum(_frame(picture, s[0] + i * PITCH, s[1]) for i in range(count)))
    # The tile borders fit just as well one rune along if a name is missing.
    for side in (x - PITCH, x + count * PITCH):
        if _is_tile(picture, side, y) and _frame(picture, side, y) > 40:
            raise ValueError(f"there are more than {count} runes in the picture")
    return [_interior(picture, x + i * PITCH, y).copy() for i in range(count)]


def learn(picture, names, folder=KNOWN):
    """Saves the runes that are new and returns their names."""
    known, new = load_known(folder), {}
    for name, image in zip(names, cut(picture, len(names))):
        both = {**known, **new}
        name = next((k for k in both if k.lower() == name.lower()), name)
        same = next((k for k, v in both.items() if similarity(v, image) >= SAME_RUNE), None)
        if same and same != name:
            raise ValueError(f"{name} looks the same as {same}")
        if name in both and not same:
            raise ValueError(f"{name} looks different from the {name} already known")
        if not same:
            new[name] = image
    Path(folder).mkdir(parents=True, exist_ok=True)
    for name, image in new.items():
        if not cv2.imwrite(str(Path(folder) / f"{name}.png"), image):
            raise ValueError(f"can't save {name}")
    return list(new)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("picture")
    parser.add_argument("names", nargs="+")
    args = parser.parse_args()
    picture = cv2.imread(args.picture)
    if picture is None:
        sys.exit(f"Can't read {args.picture}")
    try:
        new = learn(picture, args.names)
    except ValueError as e:
        sys.exit(f"Nothing saved: {e}")
    print(f"Learned {', '.join(new) or 'nothing new'}; {len(load_known())} runes known")


if __name__ == "__main__":
    main()

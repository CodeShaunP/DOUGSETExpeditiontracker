"""The prices drawn over the game, beside each reward. Only to look at: clicks go to the game."""
import tkinter as tk
import tkinter.font

import cv2
import numpy as np

from detector import ROW_RIGHT

STRIP, GREEN = "#16181d", "#5dfc76"
CLEAR = "#010203"            # this color becomes see-through
GAP = 30                     # from the end of a row, past the edge of the book
HEIGHT = 38                  # of a strip; both in normalised pixels, like the detector's
AWAY = "+-20000+-20000"


def currency_picture(master, file, size, back):
    """The picture in `file` on the color `back`, or None if there isn't one."""
    try:
        image = cv2.imdecode(np.fromfile(file, np.uint8), cv2.IMREAD_UNCHANGED)
    except (OSError, cv2.error):
        return None
    if image is None or image.ndim != 3:
        return None
    image = cv2.resize(image, (size, size), interpolation=cv2.INTER_AREA)
    if image.shape[2] == 4:         # the edges would show without the color behind them
        behind = np.array([int(back[i:i + 2], 16) for i in (5, 3, 1)])
        part = image[:, :, 3:] / 255
        image = (image[:, :, :3] * part + behind * (1 - part)).astype(np.uint8)
    return tk.PhotoImage(master=master, data=cv2.imencode(".png", image)[1].tobytes())


class Labels:
    def __init__(self, root, icon):
        """`icon` gives the picture file for "div" or "ex"."""
        self.icon = icon
        self.window = window = tk.Toplevel(root, bg=CLEAR)
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        try:
            window.attributes("-transparentcolor", CLEAR)
            window.attributes("-alpha", 0.9)
        except tk.TclError:
            pass                # only Windows has this
        self.canvas = tk.Canvas(window, bg=CLEAR, highlightthickness=0, width=1, height=1)
        self.canvas.pack()
        # Moved away rather than withdrawn: showing a withdrawn window can take focus from the game.
        window.geometry(AWAY)
        window.update_idletasks()

    def show(self, prices, area, scale):
        """`prices` is a list of (row x, middle y, Worth), in the detector's pixels."""
        self.canvas.delete("all")
        self.pictures = []       # tk drops images nobody references
        if not prices or not area:
            self.window.geometry(AWAY)
            return
        size = max(8, round(HEIGHT / scale))
        pad, inner = size // 5, size - 2 * (size // 10)        # around the text, and the picture
        font = tkinter.font.Font(self.window, family="Consolas", size=-round(size * .6), weight="bold")
        top = min(y for _, y, _ in prices)
        width = 0
        for _, y, worth in prices:
            middle = round((y - top) / scale) + size // 2
            picture = currency_picture(self.window, self.icon(worth.unit), inner, STRIP)
            self.pictures.append(picture)
            text = worth.text if picture else f"{worth.text} {worth.unit}"
            if worth.count > 1:
                text += f" ({worth.each} each)"
            left = pad + (inner + pad if picture else 0)
            right = left + font.measure(text) + pad
            self.canvas.create_rectangle(0, middle - size // 2, right, middle + size // 2, fill=STRIP, width=0)
            if picture:
                self.canvas.create_image(pad, middle, image=picture, anchor="w")
            self.canvas.create_text(left, middle, text=text, anchor="w", fill=GREEN, font=font)
            width = max(width, right)
        height = round((max(y for _, y, _ in prices) - top) / scale) + size + 1
        self.canvas.config(width=width, height=height)
        x = min(round((prices[0][0] + ROW_RIGHT + GAP) / scale), area["width"] - width)
        self.window.geometry(f"{width}x{height}+{area['left'] + x}+{area['top'] + round(top / scale) - size // 2}")

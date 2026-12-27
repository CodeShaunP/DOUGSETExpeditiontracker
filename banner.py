"""The red warning drawn over the game after a combination with an unwanted rune is picked. Clicks go to the game."""
import tkinter as tk

from labels import AWAY

RED, WHITE = "#b3141b", "#ffffff"
SIZE, TOP = .026, .03        # of the letters, and from the top of the game; both in game heights


class Banner:
    def __init__(self, root):
        self.window = window = tk.Toplevel(root, bg=WHITE)
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        window.attributes("-alpha", 0.95)       # without it, Windows never draws a window that clicks go through
        self.label = tk.Label(window, bg=RED, fg=WHITE)
        self.label.pack(padx=2, pady=2)
        self._shown = None
        # Moved away rather than withdrawn, like the prices: showing it again could take focus from the game.
        window.geometry(AWAY)
        window.update_idletasks()

    def show(self, text, area):
        """Puts `text` at the top middle of the game, or takes the warning away if there is no text or game."""
        key = (text, area) if text and area else None
        if key == self._shown:
            return
        self._shown = key
        if not key:
            self.window.geometry(AWAY)
            return
        size = max(12, round(area["height"] * SIZE))
        self.label.config(text=text, font=("Segoe UI", -size, "bold"), padx=size, pady=size // 3)
        self.window.update_idletasks()
        left = area["left"] + (area["width"] - self.window.winfo_reqwidth()) // 2
        self.window.geometry(f"+{left}+{area['top'] + round(area['height'] * TOP)}")

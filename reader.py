"""Reads a line of game text from a picture."""
import threading
from functools import cache

_one_at_a_time = threading.Lock()       # loot and rumours are read on different threads


@cache
def _engine():
    from rapidocr import RapidOCR       # takes a moment to load, and only loot needs it
    return RapidOCR(params={
        "Global.log_level": "error",
        "EngineConfig.onnxruntime.intra_op_num_threads": 1})      # leave the processor to the game


def read_line(image):
    """The text in a BGR picture of one line, or "" if there is none."""
    with _one_at_a_time:
        texts = _engine()(image, use_det=False, use_cls=False, use_rec=True).txts
    return texts[0].strip() if texts else ""

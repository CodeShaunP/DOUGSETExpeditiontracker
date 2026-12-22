"""Picture files. OpenCV's own reading and writing fails on Windows when a folder, such as the
user's name, has letters like é or ł in it, and does so without an error."""
import cv2
import numpy as np


def read_picture(file, flags=cv2.IMREAD_COLOR):
    """The picture in `file`, or None if there isn't one."""
    try:
        return cv2.imdecode(np.fromfile(file, np.uint8), flags)
    except (OSError, cv2.error):
        return None


def save_picture(file, image):
    cv2.imencode(".png", image)[1].tofile(file)

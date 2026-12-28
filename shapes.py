"""
Smooth shapes for the pill (hud.py). Tk draws circles and boxes with jagged edges, so these are worked out per pixel
at the screen's real size (coverage from the distance to the edge) and handed to Tk as images, already blended onto the
background color.
"""
import tkinter as tk

import numpy as np

CHECK = ((.27, .52, .43, .68), (.43, .68, .74, .34))      # icon strokes: x0, y0, x1, y1 in 0..1 of the button
COPY = ((.42, .42, .72, .42), (.72, .42, .72, .72), (.72, .72, .42, .72), (.42, .72, .42, .42),   # front sheet
        (.29, .58, .29, .29), (.29, .29, .58, .29))                                                 # the one behind
CROSS = ((.33, .33, .67, .67), (.67, .33, .33, .67))


def _rgb(c):
    return np.array([int(c[i:i + 2], 16) for i in (1, 3, 5)], float)


def _grid(w, h):
    return np.meshgrid(np.arange(w) + .5, np.arange(h) + .5)


def _blend(img, dist, color):
    a = np.clip(.5 - dist, 0, 1)[..., None]               # dist < 0 = inside; half a pixel each way = the soft edge
    return img * (1 - a) + _rgb(color) * a


def _round_rect(x, y, w, h, r):
    qx, qy = np.abs(x - w / 2) - (w / 2 - r), np.abs(y - h / 2) - (h / 2 - r)
    return np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - r


class Shapes:
    def __init__(self, root, bg):
        self.root, self.bg, self.cache = root, bg, {}

    def _image(self, key, w, h, draw):
        if key not in self.cache:
            if len(self.cache) > 400:
                self.cache.clear()                        # widgets keep their own reference (img=)
            img = draw(np.tile(_rgb(self.bg), (h, w, 1)))
            data = b"P6 %d %d 255\n" % (w, h) + np.rint(img).astype(np.uint8).tobytes()
            self.cache[key] = tk.PhotoImage(master=self.root, data=data, format="ppm")
        return self.cache[key]

    def dot(self, size, r, color):
        x, y = _grid(size, size)
        return self._image(("dot", size, r, color), size, size,
                           lambda i: _blend(i, np.hypot(x - size / 2, y - size / 2) - r, color))

    def box(self, w, h, r, fill):
        x, y = _grid(w, h)
        return self._image(("box", w, h, r, fill), w, h, lambda i: _blend(i, _round_rect(x, y, w, h, r), fill))

    def icon(self, size, strokes, color, width, circle=None):
        """Lines with round ends, on a filled circle or nothing. color None = empty (keeps its place)."""
        def draw(i):
            x, y = _grid(size, size)
            if circle:
                i = _blend(i, np.hypot(x - size / 2, y - size / 2) - size / 2, circle)
            if color:
                d = np.full((size, size), 1e9)
                for a in strokes:
                    x0, y0, x1, y1 = (v * size for v in a)
                    t = np.clip(((x - x0) * (x1 - x0) + (y - y0) * (y1 - y0)) / ((x1 - x0) ** 2 + (y1 - y0) ** 2), 0, 1)
                    d = np.minimum(d, np.hypot(x - x0 - t * (x1 - x0), y - y0 - t * (y1 - y0)))
                i = _blend(i, d - width / 2, color)
            return i
        return self._image(("icon", size, strokes, color, width, circle), size, size, draw)

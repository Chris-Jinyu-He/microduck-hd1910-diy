"""Small click-to-track detector for one coloured ball. NumPy only."""
import math
from numbers import Integral

import numpy as np


def _mask(rgb, color):
    # Two opponent axes remove neutral brightness. Compare hue without arctan,
    # allowing shadows and moderate changes to camera exposure.
    r, g, b = color
    u, v = r - g, (r + g - 2*b) / math.sqrt(3)
    strength = math.hypot(u, v)
    high, low = max(color), min(color)
    if strength < 32 or strength < .19 * high:
        if low < 145:  # no reliable colour or bright ball to select
            return None
        lo, hi = rgb.min(axis=2), rgb.max(axis=2)
        mask = (lo >= .72 * low) & ((hi - lo) <= max(40, high-low+20))
    else:
        red, green, blue = rgb.astype(np.float32).transpose(2, 0, 1)
        a = red - green
        b = (red + green - 2*blue) * .57735027
        u, v = u / strength, v / strength
        proj = a*u + b*v
        peak = np.maximum(np.maximum(red, green), blue)
        mask = ((proj >= max(20, .24 * strength)) &
                (proj >= (.53 * strength / high) * peak) &
                (np.abs(b*u - a*v) <= .37 * proj + 4))
    # Majority filter rejects isolated camera noise and fills tiny highlights.
    tiled = np.pad(mask.astype(np.uint8), 1)
    cols = tiled[:, :-2] + tiled[:, 1:-1] + tiled[:, 2:]
    return (cols[:-2] + cols[1:-1] + cols[2:]) >= 5


def _components(mask):
    """Yield bounding boxes of 8-connected foreground runs and pixel counts."""
    rows, bounds = np.nonzero(np.diff(np.pad(mask, ((0, 0), (1, 1))), axis=1))
    if not len(rows) or len(rows) > 1400:  # avoid unbounded work on busy backgrounds
        return
    starts, ends = bounds[::2].tolist(), bounds[1::2].tolist()
    ys = rows[::2].tolist()
    parent = list(range(len(ys)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    j = 0
    for i, (y, left, right) in enumerate(zip(ys, starts, ends)):
        while j < i and (ys[j] < y-1 or (ys[j] == y-1 and ends[j] < left)):
            j += 1
        k = j
        while k < i and ys[k] == y-1 and starts[k] <= right:
            parent[root(k)] = i
            k += 1
    boxes = {}
    for i, (y, left, right) in enumerate(zip(ys, starts, ends)):
        box = boxes.setdefault(root(i), [left, y, right, y+1, 0])
        box[0] = min(box[0], left)
        box[2] = max(box[2], right)
        box[3] = y+1
        box[4] += right-left
    yield from boxes.values()


class BallDetector:
    """Track a user-selected ball in 128x128 RGB. No output on uncertain frames."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.color = self.previous = None
        self.missed = 0

    def detect(self, rgb, seed=None):
        """Return JSON-native centre, radius, match score and seed colour, or None."""
        if seed is not None:
            self.reset()
        if not isinstance(rgb, np.ndarray) or rgb.shape != (128, 128, 3) or rgb.dtype != np.uint8:
            raise ValueError("需要 128×128 的 uint8 RGB 图像")
        if seed is not None:
            if not (isinstance(seed, (tuple, list)) and len(seed) == 2 and
                    all(isinstance(v, Integral) and not isinstance(v, bool)
                        and 0 <= v < 128 for v in seed)):
                return None
            x, y = map(int, seed)
            patch = rgb[max(0,y-3):y+4, max(0,x-3):x+4]
            self.color = np.median(patch.reshape(-1, 3), axis=0).astype(int).tolist()
        if self.color is None:
            return None
        mask = _mask(rgb, self.color)
        if mask is None:
            self.reset()
            return None
        candidates = []
        for x0, y0, x1, y1, area in _components(mask):
            w, h = x1-x0, y1-y0
            short, long = min(w,h), max(w,h)
            if short < 5 or long > 40 or area < 26 or short < .70 * long:
                continue
            fill = area / (w*h)
            if not .54 <= fill <= .94:
                continue
            # Symmetric bounding-box centre is stable under specular highlights.
            cx, cy, radius = (x0+x1)*.5, (y0+y1)*.5, (w+h)*.25
            score = 1 - .7 * abs(fill - math.pi/4) - .45 * (1 - short/long)
            if seed is not None:
                if math.hypot(cx-x-.5, cy-y-.5) > .93 * radius:
                    continue
            else:
                px, py, pr = self.previous
                offset = math.hypot(cx-px, cy-py)
                limit = min(42, 24 + 10*self.missed)
                ratio = min(radius, pr) / max(radius, pr)
                if offset > limit or ratio < .66:
                    continue
                score -= .23 * offset/limit + .40 * (1 - ratio)
            if score > .49:
                candidates.append((score, cx, cy, radius))
        candidates.sort(reverse=True)
        if not candidates or (len(candidates)>1 and candidates[0][0]-candidates[1][0] < .10):
            self.missed += 1
            if seed is not None or self.missed >= 5:
                self.reset()
            return None
        score, cx, cy, radius = candidates[0]
        self.previous = cx, cy, radius
        self.missed = 0
        return dict(x=cx, y=cy, radius=radius, color=list(self.color), confidence=score)

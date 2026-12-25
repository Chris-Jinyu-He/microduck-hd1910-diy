"""Observe a manually framed phone display and score delayed forecasts at 5 Hz."""
from collections import deque
from numbers import Integral, Real
from time import perf_counter

import numpy as np

STEP_MS = 200
HORIZON_MS = 400


def observe(frame):
    """Return actual downsampled pixels and an independent blob centroid for scoring.

    A dark, empty frame is a possible occlusion. An ambiguous crop breaks the
    track instead. At 64x64 the expected disc has diameter 6 and area ~28.
    """
    if frame.shape != (128, 128) or frame.dtype != np.uint8:
        raise ValueError("需要 128×128 的 uint8 灰度画面")
    pixels = frame.reshape(64, 2, 64, 2).mean(axis=(1, 3), dtype=np.float32)
    # The phone's four alignment marks sit just outside the active square.
    bg = np.median(pixels)
    pixels[np.ix_([0, 1, 62, 63], [0, 1, 62, 63])] = bg
    pixels -= bg
    peak = np.partition(pixels.ravel(), -10)[-10]
    if bg > 135 or np.count_nonzero(pixels > 38) > 160:
        raise ValueError("背景过亮或画面复杂，请框住黑色方形")
    if peak < 38:
        return np.zeros_like(pixels), None
    pixels = np.clip(pixels / peak, 0, 1)
    y, x = np.nonzero(pixels >= .5)
    width, height = np.ptp(x) + 1, np.ptp(y) + 1
    if not (12 <= len(x) <= 60 and 4 <= min(width, height) and
            max(width, height) <= 10 and max(width, height) <= 1.7 * min(width, height)
            and len(x) >= .45 * width * height):
        raise ValueError("亮点大小或数量异常，请重新框选")
    # Exclude weak background reflections without redrawing the observed disc.
    pixels[pixels < .2] = 0
    weights = pixels[y, x]
    center = np.array([np.average(x + .5, weights=weights),
                       np.average(y + .5, weights=weights)])
    return pixels, center


class Tracker:
    """predict(batch) takes [1,3,64,64] float32, oldest first, and returns (x, y)."""

    def __init__(self, predict):
        self.predict = predict
        self.reset()

    def reset(self):
        self.last = None
        self.samples = deque(maxlen=3)
        self.pending = {}
        self.count = 0
        self.total = self.linear_total = 0.

    def _clear_window(self):
        self.samples.clear()
        self.pending.clear()

    def _result(self, status, current=None, pred=None, past=None, error=None,
                elapsed=None, hidden=False):
        def point(a):
            return None if a is None else a.tolist()

        return dict(status=status, current=point(current), pred=point(pred),
                    past_pred=point(past), error=error, ms=elapsed, hidden=hidden,
                    n=self.count, mean=self.total / self.count if self.count else None,
                    linear_mean=self.linear_total / self.count if self.count else None)

    def push(self, frame, seq, ms):
        if (not isinstance(seq, Integral) or isinstance(seq, bool) or seq < 0 or
                not isinstance(ms, Real) or isinstance(ms, bool) or not np.isfinite(ms) or ms < 0):
            raise ValueError("帧序号和时间戳无效")
        seq, ms = int(seq), float(ms)
        status = "正在收集连续三帧"
        if self.last is not None:
            prev, stamp = self.last
            if seq <= prev or ms <= stamp:
                return self._result("已忽略重复或倒序帧")
            if (seq != prev + 1 or abs(ms - stamp - STEP_MS) > 55 or
                    (len(self.samples) >= 2 and abs(ms - self.samples[-2][0] - HORIZON_MS) > 65)):
                self._clear_window()
                status = "帧间隔异常，重新采样"
        self.last = (seq, ms)
        try:
            pixels, current = observe(frame)
        except ValueError as exc:
            self._clear_window()
            return self._result(str(exc))

        if self.samples and current is not None:
            if np.array_equal(self.samples[-1][1], pixels):
                self._clear_window()
                status = "画面重复，重新采样"
            else:
                # Training speeds are at most 10 pixels per 200 ms.
                for stamp, _, center in reversed(self.samples):
                    if center is not None:
                        if np.linalg.norm(center - current) > 10 * (ms - stamp) / STEP_MS + 3:
                            self._clear_window()
                            status = "亮点跳变，重新采样"
                        break
        elif self.samples and self.samples[-1][2] is None:
            self._clear_window()
            return self._result("未持续检测到小球", hidden=True)
        self.samples.append((ms, pixels, current))
        visible = [(t, p) for t, _, p in self.samples if p is not None]

        # Each forecast is consumed once. Never match a later detection to a
        # hidden target, or score a frame against its own prediction.
        past = error = None
        pair = self.pending.pop(seq, None)
        if pair is not None and current is not None:
            past, linear = pair
            error = float(np.linalg.norm(current - past))
            self.total += error
            self.linear_total += float(np.linalg.norm(current - linear))
            self.count += 1

        pred = elapsed = None
        if current is None:
            status = "暂未检测到小球"
        if len(self.samples) == 3 and len(visible) >= 2:
            batch = np.stack([p for _, p, _ in self.samples])[None]
            start = perf_counter()
            pred = np.asarray(self.predict(batch), dtype=float)
            elapsed = (perf_counter() - start) * 1000
            if pred.shape != (2,) or not np.isfinite(pred).all() or (pred < 0).any() or (pred > 64).any():
                self._clear_window()
                raise ValueError("预测坐标无效")
            (a, p), (b, q) = visible[-2:]
            linear = np.clip(q + (q - p) * ((ms + HORIZON_MS - b) / (b - a)), 3, 61)
            self.pending[seq + 2] = (pred.copy(), linear)
            status = "预测中" if current is not None else "短暂遮挡，依据前两帧预测"
        return self._result(status, current, pred, past, error, elapsed, current is None)

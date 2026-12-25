"""Experiment 02. Predict from observed centroids represented as canonical discs.

The detector measures positions in a 128-square crop. Tiny-JEPA and all
reported positions, speeds (px/s) and errors use the 64-square model grid.
No image, camera or servo I/O occurs here.
"""
from collections import deque
import math
from numbers import Integral, Real
from time import perf_counter

import numpy as np

_STEP = 200
_HORIZON = 400
_GRID = np.arange(64, dtype=np.float32) + .5
_DIRECTIONS = ("向右", "右下", "向下", "左下", "向左", "左上", "向上", "右上")


def _render(points):
    """Match tinyjepa.data.render without requiring training files on the board."""
    xy = np.asarray(points, dtype=np.float32)
    dx = _GRID - xy[:, 0, None]
    dy = _GRID - xy[:, 1, None]
    r2 = dy[:, :, None] ** 2 + dx[:, None, :] ** 2
    return np.clip((12 - r2) / 6, 0, 1)[None]


def _centroid(detection):
    if not isinstance(detection, dict):
        raise ValueError("需要检测结果或 None")
    xy = [detection.get(key) for key in ("x", "y")]
    if any(not isinstance(v, Real) or isinstance(v, bool) or not 0 <= v < 128 for v in xy):
        raise ValueError("球心不在 128 × 128 选区内")
    return np.asarray(xy, dtype=float) / 2


class Motion:
    """Pass predict(batch) returning [x, y] for float32 input [1, 3, 64, 64]."""

    def __init__(self, predict):
        self.predict = predict
        self.reset()

    def reset(self):
        self.last = None
        self.samples = deque(maxlen=3)
        self.pending = {}
        self.n = 0
        self.total = self.linear_total = 0.

    def _break_track(self):
        self.samples.clear()
        self.pending.clear()

    def _row(self, status, **changes):
        row = dict(status=status, direction="观察中", speed=None, current=None,
                   pred=None, past_pred=None, linear=None, error=None, ms=None,
                   n=self.n, mean=self.total / self.n if self.n else None,
                   linear_mean=self.linear_total / self.n if self.n else None)
        row.update(changes)
        return row

    def push(self, detection, seq, ms):
        """Update once per fresh frame. Missing observations break both forecasts."""
        if (not isinstance(seq, Integral) or isinstance(seq, bool) or seq < 0 or
                not isinstance(ms, Real) or isinstance(ms, bool) or not math.isfinite(ms) or ms < 0):
            self._break_track()
            raise ValueError("帧序号和时间戳无效")
        seq, ms = int(seq), float(ms)
        status = "正在收集连续三帧"
        if self.last is not None:
            prev, stamp = self.last
            if seq <= prev or ms <= stamp:
                self._break_track()
                return self._row("重复或倒序帧，重新采样")
            if (seq != prev + 1 or abs(ms - stamp - _STEP) > 55 or
                    (len(self.samples) >= 2 and abs(ms - self.samples[-2][0] - _HORIZON) > 65)):
                self._break_track()
                status = "帧间隔异常，重新采样"
        self.last = seq, ms
        if detection is None:
            self._break_track()
            return self._row("未检测到小球，等待重新捕获", direction="失去目标")
        try:
            point = _centroid(detection)
        except ValueError:
            self._break_track()
            raise

        velocity = speed = None
        direction = "观察中"
        if self.samples:
            stamp, previous = self.samples[-1]
            delta = point - previous
            dt = ms - stamp
            # Training trajectories move at most 10 px per step. Allow 3 px
            # slack for perspective and centroid noise. Avoid scoring ID swaps.
            if np.linalg.norm(delta) > 10 * dt / _STEP + 3:
                self._break_track()
                status = "位置跳变，重新采样"
            else:
                velocity = delta * (1000 / dt)
                speed = float(np.linalg.norm(velocity))
                angle = math.atan2(velocity[1], velocity[0])
                sector = math.floor(angle * 4 / math.pi + .5) % 8
                direction = "静止" if speed < 3 else _DIRECTIONS[sector]

        self.samples.append((ms, point))
        if len(self.samples) < 3:
            return self._row(status, current=point.tolist(), speed=speed, direction=direction)

        batch = _render([p for _, p in self.samples])
        start = perf_counter()
        pred = np.asarray(self.predict(batch), dtype=float)
        elapsed = (perf_counter() - start) * 1000
        if pred.shape != (2,) or not np.isfinite(pred).all() or (pred < 0).any() or (pred > 64).any():
            self._break_track()
            raise ValueError("模型返回的预测坐标无效")
        # Same output domain as ONNX. The physical crop has no reflecting walls.
        linear = np.clip(point + velocity * (_HORIZON / 1000), 0, 64)

        # Both forecasts must mature on the exact same observed frame. The
        # two-step timestamp gate above bounds elapsed time at 400 ± 65 ms.
        pair = self.pending.pop(seq, None)
        past = error = None
        if pair is not None:
            prior, baseline = pair
            past = prior.tolist()
            error = float(np.linalg.norm(point - prior))
            self.total += error
            self.linear_total += float(np.linalg.norm(point - baseline))
            self.n += 1
        self.pending[seq + 2] = (pred.copy(), linear)
        return self._row("预测中", current=point.tolist(), pred=pred.tolist(),
                         linear=linear.tolist(), past_pred=past, error=error, ms=elapsed,
                         direction=direction, speed=speed)

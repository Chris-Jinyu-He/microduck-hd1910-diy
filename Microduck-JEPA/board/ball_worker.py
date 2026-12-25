"""RGB protocol v2. One selected ball per stdio stream, no device I/O."""
import base64
import json
import sys
from time import perf_counter

from . import benchmark
from .ball import BallDetector
from .ball_motion import Motion
import numpy as np


class BallSession:
    def __init__(self, predict):
        self.detector = BallDetector()
        self.motion = Motion(predict)
        self.reset()

    def reset(self):
        self.detector.reset()
        self.motion.reset()
        self.source = None
        self.hits = self.received_frames = self.losses = self.missed = 0
        self.last_hit = None

    def request(self, req):
        if isinstance(req, dict) and len(req) == 1 and req.get("reset") is True:
            self.reset()
            return {"reset": True}
        try:
            return self._frame(req)
        except Exception:
            # An invalid input or inference failure must not leave a usable lock.
            self.reset()
            raise

    def _frame(self, req):
        if not isinstance(req, dict) or req.get("source") not in ("camera", "demo"):
            raise ValueError("无效来源")
        seq, ms, seed = req.get("seq"), req.get("ms"), req.get("seed")
        if not (type(seq) is int and 0 <= seq < 2**31 and type(ms) is int and 0 <= ms < 2**53):
            raise ValueError("无效的帧序号或时间戳")
        if seed is not None and not (isinstance(seed, list) and len(seed) == 2 and
                                     all(type(n) is int and 0 <= n < 128 for n in seed)):
            raise ValueError("无效点选")
        rgb = base64.b64decode(req.get("rgb", ""), validate=True)
        if len(rgb) != 128 * 128 * 3:
            raise ValueError("无效图像尺寸")
        if req["source"] != self.source or seed is not None:
            self.reset()
            self.source = req["source"]
        if self.motion.last is not None:
            prev, stamp = self.motion.last
            if seq <= prev or ms <= stamp:
                raise ValueError("重复或倒序帧")

        start = perf_counter()
        was_locked = self.detector.color is not None
        # A video stall can hide five missed frames without sending any pixels.
        if was_locked and (ms - self.last_hit[1] > 1000 or seq - self.last_hit[0] > 5):
            self.detector.reset()
        frame = np.frombuffer(rgb, dtype=np.uint8).reshape(128, 128, 3)
        detection = self.detector.detect(frame, seed)
        locked = self.detector.color is not None
        row = self.motion.push(detection, seq, ms)
        self.received_frames += 1
        if detection is not None:
            self.hits += 1
            self.missed = 0
            self.last_hit = seq, ms
        elif was_locked:
            self.missed = self.detector.missed if locked else 5
            if not locked:
                self.losses += 1
                self.last_hit = None
        if not locked:
            row["status"] = "未识别到小球，请重新点选" if seed is not None else "等待点选小球"
        row.update(detection=detection, locked=locked, missed=self.missed,
                   processing_ms=(perf_counter()-start)*1000, hits=self.hits,
                   received_frames=self.received_frames, losses=self.losses)
        return row


def send(row):
    print(json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(",", ":")), flush=True)


def main():
    path = benchmark.MODELS / "tiny_jepa.onnx"
    model, version = benchmark.open_model(path)
    tracker = BallSession(lambda batch: benchmark.infer(model, batch))
    send(dict(model=benchmark.digest(path), runtime=version, protocol=2))
    while True:
        # Base64 for a 128-square RGB frame occupies 65536 ASCII characters.
        line = sys.stdin.buffer.readline(66560)
        if not line:
            return
        if not line.endswith(b"\n"):
            send({"error": "请求过长或不完整，结束跟踪"})
            return
        try:
            send(tracker.request(json.loads(line)))
        except (ValueError, TypeError, RecursionError, OverflowError):
            tracker.reset()
            send({"error": "输入帧或推理结果无效，已解除跟踪"})


if __name__ == "__main__":
    main()

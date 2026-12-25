"""Offline checks using the project's actual ONNX weights and synthetic telemetry."""
import math
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from board import benchmark
from gaze_replay import simulate, ORIGIN
from tests.test_balance_window import telemetry
from tinyjepa.gaze import Gaze, LIMIT_DEG
from tinyjepa.balanced_gaze import BalancedGaze
from track import BallHandler


SELECTION = str(uuid4())


def image(i=0, **overrides):
    stamp = ORIGIN+i*200
    r = dict(remote=True, source="camera", rotation=270, zoom=100, left=0, top=0,
             captured_ms=stamp, selection=SELECTION, received=stamp/1000+.020,
             seq=i+3, hits=i+4, received_frames=i+4, locked=True, missed=0, losses=0,
             detection=dict(x=76, y=68, radius=8, confidence=.99, color=[255]*3),
             frame_xy=[76, 68], pred=[38, 34], stable=i+4, speed=0.)
    r.update(overrides)
    return r


class GazeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model, _ = benchmark.open_model(benchmark.MODELS/"tiny_jepa.onnx")

    def test_real_onnx_left_right_center_and_timeout(self):
        for dx in (-9, 9, -25, 25, 0):
            with self.subTest(dx=dx):
                rows = simulate(self.model, dx)
                angles = [r["yaw"] for r in rows]
                self.assertEqual(angles[:3], [0.]*3)
                self.assertTrue(all(abs(y) <= LIMIT_DEG and y*dx <= 0 for y in angles))
                self.assertTrue(all(abs(b-a) <= .351 for a, b in zip(angles, angles[1:])))
                self.assertEqual(angles[-1], 0.)
                self.assertIn("结束", rows[-1]["state"])
                if dx:
                    self.assertLess(min(abs(r["dx"]) for r in rows), abs(dx))
                    if abs(dx) == 9:
                        self.assertIn("居中保持", [r["state"] for r in rows])
                else:
                    self.assertFalse(any(angles))

    def test_onnx_occlusion_does_not_resume_and_top_margin(self):
        hidden = simulate(self.model, 13, hide=8)
        self.assertLess(hidden[7]["yaw"], 0)
        self.assertTrue(all(r["yaw"] == 0 and "停止" in r["state"] for r in hidden[8:]))
        edge = simulate(self.model, 13, edge=True)
        self.assertFalse(any(r["yaw"] for r in edge))
        self.assertIn("靠边", edge[-1]["state"])
        self.assertNotIn("向右", edge[-1]["state"])

    def test_vision_is_used_and_direction_must_agree(self):
        def run(pred):
            row = image(pred=pred, frame_xy=[70, 68],
                        detection=dict(image()["detection"], x=70))
            return Gaze().push(row, row["received"])
        self.assertLess(run([36, 34]), run([33, 34]))
        with self.assertRaises(ValueError):
            run([31, 34])

    def test_faults_stop_and_latch(self):
        for kwargs in (dict(remote=False), dict(rotation=90), dict(zoom=200), dict(locked=False),
                       dict(source="demo"), dict(missed=1), dict(losses=1), dict(pred=None),
                       dict(pred=[float('nan'), 32]), dict(pred=[49, 34]), dict(seq=3),
                       dict(selection=str(uuid4())), dict(hits=4), dict(frame_xy=[76, 64]),
                       dict(captured_ms=ORIGIN), dict(captured_ms=ORIGIN+300),
                       dict(received=ORIGIN/1000-.2), dict(detection=None),
                       dict(detection=dict(image()["detection"], color=[255, 20, 20]))):
            with self.subTest(fault=kwargs):
                g = Gaze()
                g.push(image(), image()["received"])
                with self.assertRaises(ValueError):
                    g.push(image(1, **kwargs), image(1)["received"])
                self.assertEqual(g.yaw, 0.)
                with self.assertRaises(ValueError):
                    g.push(image(1), image(1)["received"])

    def test_http_annotation_and_reset_on_seed(self):
        handler = object.__new__(BallHandler)
        handler.server = SimpleNamespace(summary={})
        for i, kwargs, expected in [(0, {}, True), (1, {"missed":1}, False),
                                    (2, {}, False), (0, {}, True)]:
            result, row = {}, image(i, **kwargs)
            handler.observe({"seed":[76, 68]} if not i else {}, row, result)
            handler.server.summary = row
            self.assertEqual(result["preview_yaw_deg"], row["preview_yaw_deg"])
            self.assertEqual(expected, result["preview_yaw_deg"] < 0)


def feed(g, i, row=None, *, offset=0., fail=False):
    b, s, h = telemetry(i)
    if fail:
        b["native"]["telemetry"]["failed_reads"] += 1
    return g.push(b, s, h, i/10, ORIGIN/1000+(i-100)/10+.02+offset,
                  run_id="offline", image=row)


class BalancedTests(unittest.TestCase):
    def ready(self):
        g = BalancedGaze(7)
        for i in range(100):
            self.assertIsNone(feed(g, i))
        return g

    def test_zero_velocity_three_seconds_and_yaw_only(self):
        g = self.ready()
        for i in range(100, 130):
            preview = feed(g, i, None if i%2 else image((i-100)//2))
            if i%2:
                self.assertIsNone(preview)
            else:
                self.assertEqual((preview[0], preview[1], preview[3]), (0., 0., 0.))
                self.assertTrue(-math.radians(LIMIT_DEG) <= preview[2] < 0)
        with self.assertRaisesRegex(ValueError, "expired"):
            feed(g, 130, image(15))
        self.assertTrue(g.stopped)
        self.assertEqual(g.vision.yaw, 0)

    def test_bus_failure_or_timeout_discards_intent(self):
        for reason in ("fail", "clock", "drop", "no image", "occlusion"):
            with self.subTest(reason=reason):
                g = self.ready()
                with self.assertRaises(ValueError):
                    feed(g, 100, None if reason == "no image" else image())
                    feed(g, 101, offset=1. if reason == "clock" else 0., fail=reason == "fail")
                    feed(g, 102, image(1, locked=False) if reason == "occlusion" else None)
                    feed(g, 103)
                    feed(g, 104)
                self.assertTrue(g.stopped)
                self.assertEqual(g.vision.yaw, 0)
                with self.assertRaises(ValueError):
                    feed(g, 105, image(2))


if __name__ == "__main__":
    unittest.main()

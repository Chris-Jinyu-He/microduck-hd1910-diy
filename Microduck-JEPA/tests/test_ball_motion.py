"""Exercise Experiment 02's timing and coordinate conventions without hardware."""
import json
import sys
import unittest
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from board import benchmark
from board.ball_motion import Motion
from tinyjepa.data import render


class MotionTests(unittest.TestCase):
    def setUp(self):
        self.calls = []

        def predict(batch):
            self.calls.append(batch.copy())
            return [26 + 4 * len(self.calls), 32]

        self.motion = Motion(predict)

    def send(self, seq, x, y=32, ms=None):
        detection = None if x is None else dict(x=2*x, y=2*y, confidence=.9,
                                                color=[235, 60, 20], radius=14)
        result = self.motion.push(detection, seq, 200 * seq if ms is None else ms)
        json.dumps(result, allow_nan=False)
        return result

    def test_canonical_discs_and_aligned_scores(self):
        rows = [self.send(i, 10.25 + i*4) for i in range(6)]
        batch = self.calls[0]
        self.assertEqual(batch.shape, (1, 3, 64, 64))
        self.assertEqual(batch.dtype, np.float32)
        points = np.array([[10.25, 32], [14.25, 32], [18.25, 32]], dtype=np.float32)
        np.testing.assert_array_equal(batch[0], render(points, np.ones(3, dtype=bool)))
        self.assertEqual(rows[2]["direction"], "向右")
        self.assertEqual(rows[2]["speed"], 20)
        self.assertEqual(rows[2]["linear"], [26.25, 32])
        self.assertEqual([r["n"] for r in rows], [0, 0, 0, 0, 1, 2])
        self.assertEqual(rows[5]["past_pred"], rows[3]["pred"])
        self.assertEqual(rows[5]["mean"], 3.75)
        self.assertEqual(rows[5]["linear_mean"], 0)
        self.motion.reset()
        self.assertIsNone(self.send(0, 10)["mean"])

    def test_stationary_and_diagonal(self):
        rows = [self.send(i, 12) for i in range(5)]
        self.assertEqual(rows[-1]["direction"], "静止")
        self.assertEqual(rows[-1]["linear_mean"], 0)
        self.assertEqual(rows[-1]["n"], 1)
        self.assertEqual(self.send(5, 16, 28)["direction"], "右上")
        self.assertEqual(self.send(6, 12, 32)["direction"], "左下")

    def test_loss_jump_gap_or_reordered_frame_clear_pending_only(self):
        for discontinuity in [(5, None, 1000), (5, 54, 1000), (6, 24, 1000),
                              (5, 24, 1120), (4, 24, 800), (5, 24, 799)]:
            with self.subTest(discontinuity=discontinuity):
                self.motion.reset()
                self.calls.clear()
                for i in range(5):
                    self.send(i, 10 + 2*i)
                seq, x, ms = discontinuity
                row = self.send(seq, x, ms=ms)
                self.assertIsNone(row["pred"])
                self.assertIsNone(row["past_pred"])
                self.assertIsNone(row["linear"])
                if x is None:
                    self.assertEqual(row["direction"], "失去目标")
                    self.assertIsNone(row["current"])
                self.assertEqual(row["n"], 1)
                self.assertEqual(self.send(seq+1, 26, ms=ms+200)["n"], 1)

    def test_timing_jitter_and_drift(self):
        times = [0, 208, 412, 610, 844]
        for i, ms in enumerate(times):
            row = self.send(i, 10 + .02*ms, ms=ms)
        self.assertEqual(row["n"], 1)
        self.assertAlmostEqual(row["linear_mean"], .64)
        # Both intervals individually pass, but 479 ms exceeds the pairing gate.
        row = self.send(5, 32, ms=1089)
        self.assertEqual(row["n"], 1)
        self.assertIsNone(row["pred"])

    def test_invalid_inputs_and_output(self):
        for seq, x, ms in [(0, -1, 0), (0, float("nan"), 0), (0, 64, 0),
                           (True, 11, 0), (0, 11, float("inf"))]:
            self.motion.reset()
            with self.assertRaises(ValueError):
                self.send(seq, x, ms=ms)
        self.motion.reset()
        self.motion.predict = lambda batch: [np.inf, 10]
        self.send(0, 10)
        self.send(1, 14)
        with self.assertRaises(ValueError):
            self.send(2, 18)
        self.assertIsNone(self.send(3, 22)["pred"])

    def test_real_onnx_centroid_sequence(self):
        session, _ = benchmark.open_model(benchmark.MODELS / "tiny_jepa.onnx")
        self.motion = Motion(lambda batch: benchmark.infer(session, batch))
        rows = [self.send(i, 8 + 4*i) for i in range(10)]
        self.assertEqual(rows[-1]["n"], 6)
        self.assertEqual(rows[-1]["past_pred"], rows[-3]["pred"])
        self.assertTrue(np.isfinite(rows[-1]["mean"]))


if __name__ == "__main__":
    unittest.main()

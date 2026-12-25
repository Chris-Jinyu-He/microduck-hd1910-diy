"""Camera-free tests for actual pixel input, temporal pairing and failure paths."""
import json
import sys
import unittest
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from board.tracking import Tracker


def frame(x=None, y=32):
    crop = np.full((128, 128), 16, dtype=np.uint8)
    if x is not None:
        yy, xx = np.mgrid[:128, :128]
        crop[(xx + .5 - 2*x)**2 + (yy + .5 - 2*y)**2 <= 36] = 224
    return crop


class TrackingTests(unittest.TestCase):
    def setUp(self):
        self.calls = []

        def predict(batch):
            self.calls.append(batch.copy())
            return np.array([26 + 4 * len(self.calls), 32], dtype=np.float32)

        self.tracker = Tracker(predict)

    def send(self, i, x, ms=None):
        row = self.tracker.push(frame(x), i, i * 200 if ms is None else ms)
        json.dumps(row, allow_nan=False)
        return row

    def test_pixels_and_pairing(self):
        self.send(0, 10)
        # Preserve a dim patch inside the disc, never redraw from its centroid.
        crop = frame(14)
        crop[62:66, 26:30] = 120
        self.tracker.push(crop, 1, 200)
        self.assertEqual(self.send(2, 18)["pred"], [30, 32])
        self.assertEqual(self.calls[0].shape, (1, 3, 64, 64))
        self.assertEqual(self.calls[0].dtype, np.float32)
        self.assertAlmostEqual(self.calls[0][0, 1, 32, 14], .5)
        self.assertIsNone(self.send(3, 22)["error"])
        r = self.send(4, 26)
        self.assertEqual((r["n"], r["error"], r["mean"], r["linear_mean"]), (1, 4, 4, 0))
        self.assertEqual(r["past_pred"], [30, 32])
        self.assertEqual(r["pred"], [38, 32])
        self.tracker.reset()
        self.assertIsNone(self.send(0, 10)["mean"])

    def test_hidden_target_and_hidden_input(self):
        for i in range(4):
            self.send(i, 10 + 4*i)
        r = self.send(4, None)
        self.assertTrue(r["hidden"])
        self.assertIsNotNone(r["pred"])
        self.assertFalse(self.calls[-1][0, 2].any())
        self.assertEqual(r["n"], 0)
        self.assertEqual(self.send(5, 30)["n"], 1)
        self.assertEqual(self.send(6, 34)["linear_mean"], 0)
        self.send(7, None)
        for i in range(8, 12):
            self.assertIsNone(self.send(i, None)["pred"])

    def test_discontinuous_samples(self):
        for i in range(3):
            self.send(i, 10 + 4*i)
        self.assertIsNone(self.send(2, 21)["pred"])
        self.assertIsNone(self.send(3, 21, 390)["pred"])
        self.assertIsNone(self.send(3, 18)["pred"])  # same pixels, newer sequence
        self.assertIsNone(self.send(4, 26)["past_pred"])
        self.assertIsNone(self.send(5, 30, 1110)["pred"])
        self.assertIsNone(self.send(7, 38)["pred"])
        self.assertEqual(len(self.calls), 1)

    def test_jitter_and_lost_samples_do_not_score(self):
        for i, stamp in enumerate([0, 216, 398, 631]):
            self.send(i, 10 + 4*i, stamp)
        self.assertEqual(self.send(4, 26, 806)["n"], 1)
        self.assertIsNone(self.send(6, 34)["pred"])
        self.send(7, 38, 1440)
        self.assertIsNone(self.send(8, 42, 1680)["pred"])  # cumulative drift
        self.assertEqual(self.send(9, 46, 1880)["n"], 1)

    def test_ambiguous_crop_jump_and_bad_output(self):
        for invalid in [np.maximum(frame(20), frame(42)), np.full_like(frame(), 255),
                        frame(55), np.zeros((64, 64), dtype=np.uint8)]:
            self.tracker.reset()
            self.send(0, 10)
            self.send(1, 14)
            self.assertIsNone(self.tracker.push(invalid, 2, 400)["pred"])
        self.assertEqual(len(self.calls), 0)
        self.tracker.reset()
        self.tracker.predict = lambda batch: [float("nan"), 32]
        self.send(0, 10)
        self.send(1, 14)
        with self.assertRaises(ValueError):
            self.send(2, 18)


if __name__ == "__main__":
    unittest.main()

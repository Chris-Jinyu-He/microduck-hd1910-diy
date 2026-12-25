"""Unit tests for offline replay. Uses synthetic fixtures and a fake CPU engine."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# VS Code's Run Python File starts with tests/ instead of the project on sys.path.
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from board import benchmark as bench


class FakeSession:
    def __init__(self, clock=None, latency=0.01):
        self.clock = clock
        self.latency = latency

    def run(self, outputs, feeds):
        if outputs != ["xy"] or feeds["frames"].shape != (1, 3, 64, 64):
            raise AssertionError("must perform batch-one inference")
        if self.clock:
            self.clock.now += self.latency
        return [np.array([[12, 23]], dtype=np.float32)]


class Clock:
    now = 0.0

    def perf_counter(self):
        return self.now

    def sleep(self, delay):
        self.now += delay


class BoardReplayTests(unittest.TestCase):
    def setUp(self):
        self.x = np.zeros((2, 3, 64, 64), dtype=np.float32)

    def test_fixture_headers_and_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sample.npz"
            np.savez_compressed(p, frames=self.x)
            x, pred, truth = bench.load_samples(p)
            np.testing.assert_array_equal(x, self.x)
            self.assertIsNone(pred)
            self.assertIsNone(truth)
            for data in [
                {"frames": self.x[:, :2]},
                {"frames": self.x + 2},
                {"frames": self.x * np.nan},
                {"frames": np.array([{}], dtype=object)},
                {"frames": self.x, "truth": np.zeros((1, 2), np.float32)},
                {"frames": self.x, "pred": np.zeros((2, 2), np.float64)},
            ]:
                np.savez(p, **data)
                with self.assertRaises(ValueError):
                    bench.load_samples(p)

    def test_parity_is_distinct_from_prediction_error(self):
        xy = np.array([[12, 23], [12, 23]], dtype=np.float32)
        score = bench.validate(FakeSession(), self.x, xy, xy + [3, 4])
        self.assertTrue(score["parity_ok"])
        self.assertEqual(score["mean_error_px"], 5)
        mismatch = bench.validate(FakeSession(), self.x, xy + 1, None)
        self.assertFalse(mismatch["parity_ok"])
        self.assertIsNone(mismatch["mean_error_px"])
        self.assertIsNone(bench.validate(FakeSession(), self.x, None, None)["parity_ok"])

    def test_paced_replay_and_missed_slots(self):
        with patch.object(bench, "time", Clock()) as clock:
            normal = bench.measure(FakeSession(clock), self.x, hz=5, duration=2)
            self.assertEqual(normal["runs"], 10)
            self.assertAlmostEqual(normal["elapsed_s"], 2)
            self.assertAlmostEqual(normal["replay_hz"], 5)
            self.assertAlmostEqual(normal["p95_ms"], 10)
            slow = bench.measure(FakeSession(clock, 0.25), self.x, hz=5, duration=2)
            self.assertEqual(slow["missed_slots"], 5)
            self.assertEqual(slow["runs"], 5)


if __name__ == "__main__":
    unittest.main()

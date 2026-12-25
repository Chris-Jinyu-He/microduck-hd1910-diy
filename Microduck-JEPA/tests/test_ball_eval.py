"""Independent checks of the tabletop scoring protocol, entirely in memory."""
import base64
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import zlib

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from board import ball_eval, benchmark
import numpy as np


class TabletopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        model, _ = benchmark.open_model(benchmark.MODELS / "tiny_jepa.onnx")
        cls.report = ball_eval.evaluate(lambda batch: benchmark.infer(model, batch),
                                        with_frames=True)

    def test_source_and_selection(self):
        traces = self.report["traces"]
        self.assertEqual(len(traces), self.report["clips"])
        self.assertEqual(sum(len(t["frames"]) for t in traces), self.report["frames"])
        self.assertEqual({t["kind"] for t in traces},
                         {"straight", "bounce", "occluded", "long_loss", "stationary"})
        for clip in traces:
            for i, frame in enumerate(clip["frames"]):
                self.assertEqual(frame["time_ms"], i * 200)
                self.assertEqual(frame["click"] is not None, i == 0)
                pixels = zlib.decompress(base64.b64decode(frame["rgb_z"], validate=True))
                self.assertEqual(len(pixels), 128 * 128 * 3)

    def test_independent_true_center_score(self):
        errors = []
        for trace in self.report["traces"]:
            frames = trace["frames"]
            for i, row in enumerate(frames):
                if "truth_error_px" not in row:
                    continue
                self.assertGreaterEqual(i, 4)
                self.assertTrue(all(frame["visible"] for frame in frames[i-4:i+1]))
                self.assertEqual(frames[i-2]["pred"], row["past_pred"])
                d = math.dist(frames[i-2]["pred"], row["truth"])
                b = math.dist(frames[i-2]["linear"], row["truth"])
                self.assertAlmostEqual(d, row["truth_error_px"])
                self.assertAlmostEqual(b, row["truth_linear_error_px"])
                errors.append((d, b))
        scores = self.report["scores"]
        self.assertGreaterEqual(len(errors), 100)
        self.assertEqual(len(errors), scores["all"]["n"])
        self.assertEqual(len(errors), sum(s["n"] for label, s in scores.items() if label != "all"))
        err, baseline = np.mean(errors, axis=0)
        self.assertAlmostEqual(err, scores["all"]["mean_error_px"])
        self.assertAlmostEqual(baseline, scores["all"]["linear_mean_error_px"])
        for key in ("stationary", "straight", "bounce"):
            self.assertGreater(scores[key]["n"], 0)

    def test_loss_does_not_generate_predictions_or_credit(self):
        detection = self.report["detection"]
        self.assertGreater(detection["hit_rate"], .95)
        self.assertGreater(self.report["direction"]["accuracy"], .95)
        self.assertEqual(detection["hidden_false_positives"], 0)
        self.assertEqual(detection["locked_out_detections"], 0)
        self.assertEqual(detection["stale_predictions"], 0)
        self.assertEqual(detection["short_gaps"], detection["immediate_reacquisitions"])
        for key in ("occluded", "after_loss"):
            score = self.report["scores"][key]
            self.assertGreater(score["windows"], 0)
            self.assertEqual(score["n"], 0)
            self.assertIsNone(score["mean_error_px"])
            self.assertIsNone(score["linear_mean_error_px"])

    def test_no_detection_no_prediction_even_with_known_truth(self):
        # A perfect simulator label must never replace a missing measurement.
        with patch.object(ball_eval.BallDetector, "detect", return_value=None) as detect:
            report = ball_eval.evaluate(lambda _: self.fail("predicted without observations"))
        self.assertEqual(report["scores"]["all"]["n"], 0)
        self.assertEqual(report["detection"]["true_positives"], 0)
        self.assertEqual(detect.call_count, report["frames"])
        for call, row in zip(detect.call_args_list,
                             (f for t in report["traces"] for f in t["frames"])):
            rgb, click = call.args
            self.assertFalse(call.kwargs)
            self.assertEqual(rgb.shape, (128, 128, 3))
            self.assertEqual(rgb.dtype, np.uint8)
            self.assertEqual(click is None, row["seq"] != 0)
            self.assertNotIn("rgb_z", row)


if __name__ == "__main__":
    unittest.main()

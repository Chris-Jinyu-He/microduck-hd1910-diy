"""Offline checks for temporal leakage, self-supervision and exported weights."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Direct file execution needs the project root, discovery already supplies it.
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(ROOT))

import numpy as np
import onnx
import torch

from run import load_experiment
from tinyjepa.data import baselines, categories, observation, windows
from tinyjepa.infer import demo, infer, load_cpu
from tinyjepa.model import TinyJEPA, objective


class PredictionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # A public inference-only copy contains no saved training run.
        # Partial runs must still pass the original report and parity checks.
        artifacts = ("results/metrics.json", "models/tiny_jepa.pt", "models/sample.npz")
        if any((ROOT / path).exists() for path in artifacts):
            cls.session, cls.report = load_experiment()
        else:
            cls.session = load_cpu(ROOT / "models/tiny_jepa.onnx")
            cls.report = None

    def test_future_never_enters_observation(self):
        clips, mask = windows("test", 16)
        frames = observation(clips, mask)
        clips[:, 3:] = 0
        np.testing.assert_array_equal(observation(clips, mask), frames)
        self.assertEqual(frames.shape, (16, 3, 64, 64))
        self.assertEqual([i.name for i in self.session.get_inputs()], ["frames"])

    def test_baselines_use_visible_times(self):
        # If the latest frame is missing, extrapolate from t=1 over three steps.
        past = np.array([[[5, 6], [6, 8], [60, 60]]], dtype="f")
        still, linear = baselines(past, np.array([[True, True, False]]))
        np.testing.assert_array_equal(still, [[6, 8]])
        np.testing.assert_array_equal(linear, [[9, 14]])

    def test_test_groups_do_not_overlap(self):
        if self.report is None:
            self.skipTest("Training report not distributed with inference-only copy")
        clips, visible = windows("test", self.report["n_test"])
        masks = categories(clips, visible)
        for key, mask in masks.items():
            self.assertEqual(int(mask.sum()), self.report["scores"][key]["n"])
        np.testing.assert_array_equal(sum(masks[k] for k in ("straight", "bounce", "occluded")),
                                      np.ones(len(visible), dtype=int))

    def test_teacher_and_probe_are_frozen(self):
        model = TinyJEPA()
        teacher = model.teacher()
        objective(model, teacher, torch.rand((8, 4, 32, 32))).backward()
        for module in (teacher, model.readout):
            self.assertTrue(all(p.grad is None for p in module.parameters()))
        for module in (model.encoder, model.predictor):
            self.assertTrue(any(p.grad is not None and p.grad.abs().sum() > 0
                                for p in module.parameters()))

    def test_checkpoint_and_export_match(self):
        onnx.checker.check_model(str(ROOT / "models/tiny_jepa.onnx"))
        if self.report is None:
            self.skipTest("Training checkpoint and replay sample not distributed")
        checkpoint = torch.load(ROOT / "models/tiny_jepa.pt", map_location="cpu", weights_only=True)
        model = TinyJEPA().eval()
        model.load_state_dict(checkpoint["model"])
        with np.load(ROOT / "models/sample.npz", allow_pickle=False) as samples:
            x = samples["frames"]
            self.assertEqual(len(x), 96)
            pred = infer(self.session, x)
            np.testing.assert_allclose(pred, samples["pred"], atol=.001, rtol=0)
            with torch.no_grad():
                ref = model(torch.from_numpy(x)).numpy()
            np.testing.assert_allclose(pred, ref, atol=.001, rtol=0)

    def test_forecast_horizon_and_boundaries(self):
        for mode in ("straight", "bounce", "occluded"):
            rows = demo(self.session, mode, 42)["frames"]
            self.assertEqual(len(rows), 52)
            for i, row in enumerate(rows):
                if 2 <= i < len(rows) - 2:
                    future = rows[i + 2]
                    self.assertEqual(row["truth"], [future["x"], future["y"]])
                    self.assertTrue(np.isfinite(row["jepa"]).all())
                else:
                    self.assertIsNone(row["jepa"])


if __name__ == "__main__":
    unittest.main()

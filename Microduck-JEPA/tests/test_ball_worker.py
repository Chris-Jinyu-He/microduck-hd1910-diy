"""Run the RGB worker against in-memory synthetic balls and local ONNX."""
import base64
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(ROOT))

from board import benchmark
from board.ball_worker import BallSession
from tests.test_ball import BLUE, RED, scene


def packet(seq, x=40, source="demo", **extra):
    balls = [(101, 86, 8, RED)]
    if x is not None:
        balls.append((x, 50, 8, BLUE))
    rgb = scene(*balls)
    return dict(seq=seq, ms=seq*200, source=source,
                rgb=base64.b64encode(rgb.tobytes()).decode("ascii"), **extra)


class RGBWorkerTests(unittest.TestCase):
    def setUp(self):
        self.session = BallSession(lambda batch: [30.0, 25.0])

    def test_source_change_and_reselection(self):
        call = self.session.request
        self.assertFalse(call(packet(0))["locked"])
        first = call(packet(1, seed=[40, 50]))
        self.assertTrue(first["locked"])
        self.assertEqual(first["detection"]["x"], 40)
        self.assertEqual(first["current"], [20, 25])
        for i in range(2, 6):
            r = call(packet(i, seed=None))
        self.assertEqual((r["n"], r["hits"], r["received_frames"]), (1, 5, 5))
        r = call(packet(0, seed=[101, 86]))
        self.assertEqual(r["current"], [50.5, 43])
        self.assertIsNone(r["pred"])
        self.assertEqual((r["n"], r["hits"], r["received_frames"]), (0, 1, 1))
        r = call(packet(0, source="camera"))
        self.assertFalse(r["locked"])
        self.assertIsNone(r["current"])
        self.assertEqual(r["hits"], 0)
        r = call(packet(1, source="camera", seed=[2, 2]))
        self.assertFalse(r["locked"])

    def test_losses_clear_pending_predictions_and_require_click(self):
        call = self.session.request
        call(packet(0, seed=[40, 50]))
        call(packet(1))
        self.assertIsNotNone(call(packet(2))["pred"])
        r = call(packet(3, None))
        self.assertTrue(r["locked"])
        self.assertEqual(r["missed"], 1)
        for key in ("detection", "current", "linear", "pred", "past_pred", "speed"):
            self.assertIsNone(r[key])
        r = call(packet(4))
        self.assertEqual((r["n"], r["missed"]), (0, 0))
        self.assertIsNone(r["past_pred"])
        self.assertIsNone(r["pred"])
        for i in range(5, 10):
            r = call(packet(i, None))
        self.assertEqual((r["locked"], r["losses"], r["missed"]), (False, 1, 5))
        r = call(packet(10))
        self.assertEqual((r["hits"], r["received_frames"], r["losses"]), (4, 11, 1))
        self.assertIsNone(r["current"])
        self.assertTrue(call(packet(11, seed=[40, 50]))["locked"])
        self.assertFalse(call(packet(18))["locked"])

    def test_malformed_packets_clear_state(self):
        call = self.session.request
        for bad in (None, [], {"reset": 1}, {"rgb": "AAAA", "source": "demo", "seq": 2, "ms": 400},
                    packet(0), packet(1, seed=[128, 0]), packet(1, seed=[False, 0]),
                    packet(1, source="other"), dict(packet(1), ms=200.0), dict(packet(1), rgb="$$$")):
            self.assertTrue(call(packet(0, seed=[40, 50]))["locked"])
            with self.assertRaises((ValueError, TypeError)):
                call(bad)
            self.assertFalse(call(packet(2))["locked"])

    def test_stdio_real_model_and_invalid_input_recovery(self):
        messages = [json.dumps(packet(i, 40+6*i, seed=None if i else [40, 50]))
                    for i in range(6)]
        messages.extend(["{", json.dumps(packet(7)), '{"reset":true}'])
        data = subprocess.check_output([sys.executable, "-B", "-u", "-m", "board.ball_worker"],
                                       input=("\n".join(messages)+"\n").encode(),
                                       cwd=ROOT, timeout=30)
        rows = [json.loads(s) for s in data.splitlines()]
        self.assertEqual(rows[0]["protocol"], 2)
        self.assertEqual(rows[0]["model"], benchmark.digest(benchmark.MODELS/"tiny_jepa.onnx"))
        self.assertEqual([row["n"] for row in rows[1:7]], [0, 0, 0, 0, 1, 2])
        self.assertEqual(rows[5]["past_pred"], rows[3]["pred"])
        self.assertGreaterEqual(rows[5]["processing_ms"], rows[5]["ms"])
        self.assertEqual(rows[5]["direction"], "向右")
        self.assertIsInstance(rows[5]["error"], float)
        self.assertIsInstance(rows[7]["error"], str)
        self.assertFalse(rows[8]["locked"])
        self.assertEqual(rows[9], {"reset": True})


if __name__ == "__main__":
    unittest.main()

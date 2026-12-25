"""Offline file tests. No camera, controller, connection or project output."""
import csv
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.test_balance_window import telemetry
from tinyjepa.trial_log import TrialLog


class TrialLogTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def make_log(self):
        log = TrialLog(self.root)
        self.addCleanup(log.finish, "aborted", "cleanup", neutral="unknown")
        return log

    def summary(self, log):
        return json.loads((log.directory / "summary.json").read_text(encoding="utf-8"))

    def rows(self, log):
        with (log.directory / "samples.csv").open(newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def test_outcomes_without_samples_are_retained(self):
        log = self.make_log()
        self.assertRegex(log.relative, r"^results/follow/\d{8}-\d{6}-[0-9a-f]{8}$")
        self.assertEqual(self.root / log.relative, log.directory)
        self.assertEqual(self.summary(log)["outcome"], "incomplete")
        log.finish("blocked", "请检查总线", neutral="not sent")
        log.finish("completed", "ignored", neutral="confirmed")
        self.assertFalse(self.rows(log))
        result = self.summary(log)
        self.assertEqual(result["outcome"], "blocked")
        self.assertEqual(result["message"], "请检查总线")
        self.assertEqual(result["neutral"], "not sent")
        self.assertEqual(result["samples"], 0)
        self.assertTrue(result["finished_at"])

    def test_measurements_commands_and_frames(self):
        b, s, h = telemetry(8)
        j = next(j for j in b["native"]["joints"] if j["id"] == 32)
        j.update(position_rad=math.radians(-1.5), volts=6.8, temperature_c=31)
        s["head"][2] = math.radians(-1.)
        row = dict(bus=b, state=s, health=h, seq=5, token="private")
        frame = dict(seq=9, captured_ms=1798206000000, locked=True, stable=4,
                     detection=dict(radius=9, confidence=.95), frame_xy=[90, 45.5],
                     pred=[46, 22], rgb=b"private", selection="private")
        log = self.make_log()
        log.record(row, None, active=False, count=0, peak=0)
        log.record(row, frame, active=True, count=1, peak=1.25, sent_yaw=math.radians(-1.25))
        j["feedback_fresh"] = False
        log.record(row, frame, active=True, count=2, peak=1.25, sent_yaw=0.)
        log.finish("aborted", "通信中断", neutral="unknown")
        a, b, c = self.rows(log)
        self.assertEqual(a["ack_yaw_deg"], "")
        self.assertEqual(float(b["ack_yaw_deg"]), -1.25)
        self.assertEqual(float(b["head_intent_deg"]), -1.)
        self.assertEqual(float(b["servo32_deg"]), -1.5)
        self.assertEqual(float(b["servo32_v"]), 6.8)
        self.assertEqual(int(b["failed_reads"]), 7)
        self.assertEqual(float(b["observed_y_px"]), 45.5)
        self.assertEqual(float(b["predicted_x_px"]), 92.)
        self.assertEqual(float(b["predicted_y_px"]), 44.)
        self.assertEqual(float(c["ack_yaw_deg"]), 0.)
        self.assertEqual(c["servo32_deg"], "")
        result = self.summary(log)
        self.assertEqual((result["samples"], result["replies"], result["peak_deg"]), (3, 2, 1.25))
        self.assertEqual(result["outcome"], "aborted")
        self.assertNotIn("private", str((a, b, c, result)))

    def test_incomplete_inputs_are_not_stored_as_strings(self):
        log = self.make_log()
        log.record(None, None, active=False, count=0, peak=0)
        log.record({"bus": {"native": {"joints": None}}, "seq": "=invalid"},
                   {"pred": [None], "frame_xy": [float("inf"), "=invalid"]},
                   active=False, count=0, peak=0)
        a, b = self.rows(log)
        self.assertFalse(a["battery_v"])
        self.assertFalse(a["imu_ready"])
        self.assertFalse(a["locked"])
        self.assertFalse(b["observed_x_px"])
        self.assertFalse(b["predicted_x_px"])
        self.assertNotIn("invalid", str(b))

    def test_existing_directory_is_never_reused(self):
        with patch("tinyjepa.trial_log.secrets.token_hex", side_effect=["a"*8, "a"*8, "b"*8]):
            first, second = self.make_log(), self.make_log()
        self.assertNotEqual(first.directory, second.directory)

    def test_rejects_redirected_output(self):
        (self.root / "results").symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(OSError):
            TrialLog(self.root)
        self.assertFalse((self.root / "follow").exists())


if __name__ == "__main__":
    unittest.main()

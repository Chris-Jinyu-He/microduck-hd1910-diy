"""Offline synthetic VelStand telemetry, with no camera or robot transport."""
import copy
import sys
import unittest
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.test_pose_gate import sample
from tinyjepa.balance_window import BalanceWindow, VELSTAND_SHA256


def telemetry(i):
    b, s, h = sample("balance")
    b.update(cycle=3000 + i * 5, active_model={"sha256": VELSTAND_SHA256})
    s["policy"] = "walk"
    h["control_loop"].update(ticks=b["cycle"] + 1, missed=3)
    h["imu"]["stale_blocks"] = 1
    return b, s, h


def step(w, i, data=None, *, now=None, run_id="sim"):
    return w.push(*(data or telemetry(i)), i / 10 if now is None else now, run_id=run_id)


class BalanceWindowTests(unittest.TestCase):
    def test_exact_start_and_exclusive_end(self):
        w = BalanceWindow(failed_reads=7)
        for i in range(130):
            data = telemetry(i)
            if i > 100:
                data[1]["head"][2] = -.031
            before = copy.deepcopy(data)
            self.assertIs(step(w, i, data), i >= 100)
            self.assertEqual(data, before)
        with self.assertRaisesRegex(ValueError, "expired"):
            step(w, 130)
        self.assertTrue(w.stopped)
        with self.assertRaisesRegex(ValueError, "trial stopped"):
            step(w, 131)

    def test_must_complete_zero_input_balance_first(self):
        w = BalanceWindow(7)
        for i in range(100):
            step(w, i)
        b, s, h = telemetry(100)
        s["head"][2] = -.03
        with self.assertRaisesRegex(ValueError, "head command"):
            step(w, 100, (b, s, h))
        self.assertTrue(w.stopped)

    def test_discontinuity_and_restarts(self):
        for time_s, run in ((.151, "sim"), (0, "sim"), (float("nan"), "sim"),
                            (.1, "restarted"), (.1, ""), (.1, None)):
            with self.subTest(time=time_s, run=run):
                w = BalanceWindow(7)
                self.assertFalse(step(w, 0))
                with self.assertRaises(ValueError):
                    step(w, 1, now=time_s, run_id=run)
                self.assertTrue(w.stopped)
                with self.assertRaises(ValueError):
                    step(w, 1)

    def test_malformed_or_unhealthy_never_recovers(self):
        for path, value, reason in (
                ("b.active_model.sha256", "not the deployed model", "wrong policy or model"),
                ("b.active_model", None, "trial stopped"),
                ("s.policy", "held", "wrong policy or model"),
                ("b.cycle", 3000, "stale or reset"),
                ("b.cycle", 3020, "clocks discontinuous"),
                ("h.control_loop.ticks", 0, "stale or reset"),
                ("h.control_loop.ticks", True, "invalid controller ticks"),
                ("h.control_loop.missed", 4, "missed tick"),
                ("h.imu.stale_blocks", 2, "stale IMU"),
                ("b.native.telemetry.failed_reads", 8, "bus error"),
                ("s.safety.fallen", True, "fall or lifted"),
                ("s.move.requested", [0, 0, .01], "nonzero move"),
                ("s.move.applied", [0, .02, 0], "nonzero move"),
                ("h.motors.max_c", 50, "hot motor"),
                ("h.healthy", False, "controller healthy=False"),
                ("h.control_loop.target_hz", 51, "controller target 51 Hz"),
                ("h.control_loop.achieved_hz", 48.7, "controller achieved 48.7 Hz")):
            with self.subTest(field=path, value=value):
                w = BalanceWindow(7)
                step(w, 0)
                b, s, h = telemetry(1)
                row = {"b": b, "s": s, "h": h}
                *parents, key = path.split(".")
                for parent in parents:
                    row = row[parent]
                row[key] = value
                with self.assertRaisesRegex(ValueError, reason):
                    step(w, 1, (b, s, h))
                self.assertTrue(w.stopped)
                with self.assertRaises(ValueError):
                    step(w, 1)

    def test_counter_drift_even_if_reported_rate_is_healthy(self):
        w = BalanceWindow(7)
        with self.assertRaisesRegex(ValueError, "clocks discontinuous"):
            for i in range(10):
                b, s, h = telemetry(i)
                b["cycle"] -= i
                h["control_loop"]["ticks"] -= i
                step(w, i, (b, s, h))
        self.assertTrue(w.stopped)

    def test_head_voltage_drop_stops_walk_tracking(self):
        w = BalanceWindow(7)
        for i in range(102):
            b, s, h = telemetry(i)
            h["battery"]["volts"] = 6.74
            yaw = next(j for j in b["native"]["joints"] if j["id"] == 32)
            yaw["volts"] = 6.5
            self.assertEqual(step(w, i, (b, s, h)), i >= 100)
        b, s, h = telemetry(102)
        next(j for j in b["native"]["joints"] if j["id"] == 32)["volts"] = 6.4
        with self.assertRaisesRegex(ValueError, "voltage #32"):
            step(w, 102, (b, s, h))
        self.assertTrue(w.stopped)

    def test_bus_anomaly_while_tracking(self):
        w = BalanceWindow(7)
        for i in range(101):
            step(w, i)
        b, s, h = telemetry(101)
        b["native"]["telemetry"]["failed_reads"] += 1
        with self.assertRaisesRegex(ValueError, "bus error"):
            step(w, 101, (b, s, h))
        self.assertTrue(w.stopped)


if __name__ == "__main__":
    unittest.main()

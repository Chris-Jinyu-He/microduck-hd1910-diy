"""Exercise the actual SSH peer code against a dummy daemon. No SSH/network/hardware."""
import math
from pathlib import Path
import sys
import unittest
from uuid import uuid4
from unittest.mock import patch

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tinyjepa.connection import Connection
from tests.test_balance_window import telemetry
from tinyjepa.duck_relay import Relay, Daemon
from tinyjepa.mac_link import ssh_args, Link, display, baseline_for, MODEL
from tinyjepa.demo_wire import fake_argv
from board import benchmark


BASE = {"run":"simulation", "errors":7}


class Lab:
    def __init__(self):
        self.intent = 0.
        self.calls = []
        self.i = 0
        self.fault = False

    def state(self):
        return {"head":[0., 0., self.intent, 0.]}

    def set_yaw(self, yaw):
        self.calls.append(yaw)
        self.intent = yaw

    def sample(self):
        b, s, h = telemetry(self.i)
        s.update(self.state())
        h.update(cpu_temp_c=52., cpu_throttle={"level":0})
        if self.fault:
            b["native"]["telemetry"]["failed_reads"] += 1
        return b, s, h, BASE["run"]


class MacTests(unittest.TestCase):
    def setUp(self):
        self.lab = Lab()
        self.relay = Relay(self.lab, BASE)
        mock = patch("tinyjepa.duck_relay.time.monotonic", side_effect=lambda: self.lab.i / 10)
        mock.start()
        self.addCleanup(mock.stop)

    def ready(self):
        for i in range(101):
            self.lab.i = i
            sample = self.relay.poll()
            self.assertEqual(sample["ready"], i == 100)
        return sample["seq"]

    def test_observer_and_unsettled_reject(self):
        for relay in (Relay(self.lab), self.relay):
            row = relay.poll()
            self.assertEqual(display(row)["mode"], "Walk")
            self.assertEqual(baseline_for(row), BASE)
            with self.assertRaises(ValueError):
                relay.yaw(row["seq"], .001)
            relay.finish()
        self.assertFalse(self.lab.calls)

    def test_one_output_one_readback_and_neutral(self):
        seq = self.ready()
        self.relay.yaw(seq, .005)
        self.lab.i += 1
        sample = self.relay.poll()
        self.assertAlmostEqual(display(sample)["head_deg"], math.degrees(.005))
        self.relay.finish()
        self.relay.finish()
        self.assertEqual(self.lab.calls, [.005, 0.])

    def test_bus_failure_then_clear(self):
        seq = self.ready()
        self.relay.yaw(seq, -.004)
        self.lab.i += 1
        self.lab.fault = True
        with self.assertRaisesRegex(ValueError, "bus"):
            self.relay.poll()
        self.relay.finish()
        self.assertEqual(self.lab.calls, [-.004, 0.])

    def test_external_override_is_not_cleared(self):
        seq = self.ready()
        self.relay.yaw(seq, .004)
        self.lab.i += 1
        self.lab.intent = -.012
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.relay.poll()
        with self.assertRaisesRegex(ValueError, "owner"):
            self.relay.finish()
        self.assertEqual(self.lab.calls, [.004])

    def test_limits_timing_and_replay(self):
        seq = self.ready()
        with self.assertRaises(ValueError):
            self.relay.yaw(seq-1, .002)
        with self.assertRaises(ValueError):
            self.relay.yaw(seq, float("nan"))
        for yaw in [.04, -.04, .02, True]:
            self.lab.i += 1
            seq = self.relay.poll()["seq"]
            with self.assertRaises(ValueError):
                self.relay.yaw(seq, yaw)
        self.assertFalse(self.lab.calls)
        self.lab.i += 1
        seq = self.relay.poll()["seq"]
        self.relay.yaw(seq, .003)
        with self.assertRaises(ValueError):
            self.relay.yaw(seq, .002)
        self.lab.i += 4
        self.assertLessEqual(self.relay.deadline(), .0001)
        self.relay.finish()
        self.assertEqual(self.lab.calls, [.003, 0.])

    def test_method_allowlist_and_address(self):
        label = lambda: "t" + uuid4().hex[:12]
        cfg = Connection(label(), label(), label(), 1)
        argv = ssh_args(BASE, cfg)
        self.assertIn("-oStrictHostKeyChecking=yes", argv)
        self.assertIn("-oBatchMode=yes", argv)
        self.assertEqual(argv[-2], cfg.ssh_user + "@" + cfg.host)
        self.assertIn(cfg.expected_hostname, argv[-1])
        self.assertIn(cfg.ssh_user, argv[-1])
        self.assertIn(str(cfg.socket_path), argv)
        self.assertEqual(MODEL, benchmark.digest(benchmark.MODELS/"tiny_jepa.onnx"))
        d = Daemon()
        with self.assertRaises(ValueError):
            d.call("robot.enable")
        with patch.object(d, "call", return_value={"accepted":False}) as call:
            with self.assertRaises(ValueError):
                d.set_yaw(-.01)
            call.assert_called_once_with("robot.head", {"neck_pitch":0., "head_pitch":0.,
                                                       "head_yaw":-.01, "head_roll":0.})


class PipeTests(unittest.TestCase):
    def test_actual_serialized_observer_blocks_writes(self):
        client = Link(simulation=fake_argv(None))
        try:
            result = client.request("poll", timeout=3)
            with self.assertRaisesRegex(RuntimeError, "slot"):
                client.request("yaw", seq=result["seq"], yaw=.005)
        finally:
            client.close()

    def test_watchdog_resets_after_missing_next_message(self):
        client = Link(simulation=fake_argv(BASE))
        try:
            client.request("poll", timeout=3)
            self.assertEqual(client.proc.wait(timeout=2), 0)
            self.assertIn(b"watchdog", client.proc.stdout.read())
            client.closed = True
        finally:
            client.close()


if __name__ == "__main__":
    unittest.main()

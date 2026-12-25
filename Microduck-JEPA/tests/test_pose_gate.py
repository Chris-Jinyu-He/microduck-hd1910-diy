"""Synthetic measurements only. These tests do not talk to a controller."""
import copy
import math
import sys
import unittest
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tinyjepa.pose_gate import verify_pose


def sample(phase):
    on = phase != "idle"
    joints = [dict(id=i+k, feedback_fresh=True, calibrated=True, consecutive_missing=0,
                   sample_age_ms=4, position_rad=0.0, speed_raw=0, volts=7.4,
                   temperature_c=33, load_raw=0) for i in (20, 30, 10) for k in range(5)]
    native = dict(joints=joints, torque_enabled=on, torque_state_confirmed=on,
                  hd1910=dict(restore_pending=on, temporary_gains_applied=on),
                  telemetry=dict(failed_reads=7), sample_age_ms=4,
                  stale_joint_ids=[], held_joint_ids=[], all_joints_fresh=True,
                  motion_enabled=True, calibration_complete=True, imu_mount_verified=True,
                  imu_ready=True, imu_status=0, imu_age_ms=None, imu_age_upper_bound_ms=30)
    guard = dict(tilt_deg=0.5, tilt_tolerance_deg=10., ready=phase == "home",
                 max_joint_error_deg=2.13, joint_tolerance_deg=5.)
    b = dict(build="replica-0232-feetech-control.69", mode="motion", phase="control",
             last_cycle_error=None, startup_pose_ready=True, homed=on and phase != "homing",
             torque_off_pending=False, policy_enabled=phase in ("balance", "tracking"),
             home_start_guard=guard, partial_sample=False, fresh_sample=True,
             all_joints_fresh=True, native=native)
    s = dict(safety=dict(limp=not on, fallen=False, picked_up=False, gravity=[-.009, 0., -.99996]),
             head=[0., 0., 0., 0.], move=dict(requested=[0]*3, applied=[0]*3))
    h = dict(healthy=True, bus=dict(consecutive_errors=0), battery=dict(volts=7.34),
             imu=dict(ready=True, consecutive_stale_blocks=0), motors=dict(max_c=36),
             control_loop=dict(achieved_hz=49.994, target_hz=50, last_tick_age_ms=10))
    return b, s, h


class PoseGateTests(unittest.TestCase):
    def reject(self, phase, *changes):
        for path, value in changes:
            with self.subTest(phase=phase, field=path, value=value):
                b, s, h = sample(phase)
                row = {"b": b, "s": s, "h": h, "n": b["native"], "j": b["native"]["joints"][0]}
                *parents, field = path.split(".")
                for key in parents:
                    row = row[key]
                row[field] = value
                with self.assertRaises(ValueError):
                    verify_pose(b, s, h, phase, 7)

    def test_phases_and_purity(self):
        for phase in ("idle", "homing", "home", "enabling", "balance", "tracking", "stopping"):
            b, s, h = sample(phase)
            before = copy.deepcopy((b, s, h))
            self.assertIsNone(verify_pose(b, s, h, phase, 7))
            self.assertEqual(before, (b, s, h))
        self.assertIsNone(verify_pose(*sample("idle"), "homing", 7))
        for transition in ("enabling", "stopping"):
            self.assertIsNone(verify_pose(*sample("balance"), transition, 7))
        with self.assertRaises(ValueError):
            verify_pose(*sample("idle"), "walk", 7)

    def test_phase_transitions(self):
        self.reject("idle", ("n.hd1910.restore_pending", True), ("s.safety.limp", False),
                    ("n.torque_enabled", True), ("b.policy_enabled", True), ("b.homed", True))
        self.reject("homing", ("b.policy_enabled", True), ("b.torque_off_pending", True))
        self.reject("home", ("b.home_start_guard.ready", False), ("b.homed", False),
                    ("b.policy_enabled", True), ("b.home_start_guard.max_joint_error_deg", 6))
        self.reject("tracking", ("b.policy_enabled", False), ("n.torque_state_confirmed", False))
        self.reject("balance", ("b.policy_enabled", False), ("s.safety.limp", True))
        with self.assertRaises(ValueError):
            verify_pose(*sample("idle"), "stopping", 7)

    def test_no_motion_or_cross_axis_commands(self):
        for phase in ("tracking", "stopping"):
            b, s, h = sample(phase)
            s["head"] = [.003, -.003, -.035, .003]
            verify_pose(b, s, h, phase, 7)
            self.reject(phase, ("s.head", [0, .004, 0, 0]), ("s.head", [0, 0, .0351, 0]),
                        ("s.move.requested", [.00001, 0, 0]), ("s.move.applied", [0, 0, -.01]))
        self.reject("balance", ("s.head", [0, 0, .0021, 0]), ("s.head", [0]*3))

    def test_controller_bus_and_imu(self):
        self.reject("home", ("b.build", "old"), ("b.phase", "holding"), ("b.mode", "commissioning"),
                    ("b.fresh_sample", False), ("b.partial_sample", True), ("n.stale_joint_ids", [32]),
                    ("n.held_joint_ids", [30]), ("n.sample_age_ms", 100), ("b.last_cycle_error", "err"),
                    ("n.telemetry.failed_reads", 8), ("n.telemetry.failed_reads", 0),
                    ("h.bus.consecutive_errors", 1), ("h.control_loop.achieved_hz", 46),
                    ("n.imu_age_upper_bound_ms", 132), ("n.imu_age_ms", 120), ("n.imu_ready", False),
                    ("n.imu_mount_verified", False), ("h.imu.consecutive_stale_blocks", 1),
                    ("s.safety.fallen", True), ("s.safety.picked_up", True),
                    ("s.safety.gravity", [0, 0, 0]), ("s.safety.gravity", [1, 0, 0]),
                    ("s.safety.gravity", [.18, 0, -.984]), ("b.home_start_guard.tilt_deg", 10.1))

    def test_individual_joint_and_power(self):
        self.reject("idle", ("n.joints", []), ("j.id", 10), ("j.id", 1), ("j.feedback_fresh", False),
                    ("j.volts", 7.09), ("j.volts", 8.41), ("j.load_raw", -100), ("j.speed_raw", -6),
                    ("h.battery.volts", 7.24), ("j.temperature_c", 50), ("j.temperature_c", 0))
        self.reject("balance", ("j.load_raw", -500), ("h.motors.max_c", 50))
        for phase in ("homing", "home", "enabling", "stopping"):
            self.reject(phase, ("j.volts", 6.99), ("h.battery.volts", 6.99))
        b, s, h = sample("balance")
        b["native"]["joints"][3].update(volts=7.0, load_raw=-100)
        verify_pose(b, s, h, "balance", 7)

    def test_walk_voltage_floor_inclusive_for_battery_and_each_joint(self):
        for phase in ("balance", "tracking"):
            b, s, h = sample(phase)
            h["battery"]["volts"] = 6.5
            for joint in b["native"]["joints"]:
                joint["volts"] = 6.5
            verify_pose(b, s, h, phase, 7)
            self.reject(phase, ("h.battery.volts", 6.499), ("j.volts", 6.499),
                        ("h.battery.volts", 8.41), ("j.volts", 8.41),
                        ("h.battery.volts", math.nan), ("j.volts", math.nan))

    def test_bad_types_and_missing_data_fail_closed(self):
        self.reject("idle", ("j.volts", math.nan), ("h.control_loop.last_tick_age_ms", -2),
                    ("j.load_raw", float("inf")), ("s.head", [False, 0, 0, 0]),
                    ("n.imu_status", False), ("h.healthy", 1), ("b.native", None))
        with self.assertRaises(ValueError):
            verify_pose({}, {}, {}, "idle", 7)


if __name__ == "__main__":
    unittest.main()

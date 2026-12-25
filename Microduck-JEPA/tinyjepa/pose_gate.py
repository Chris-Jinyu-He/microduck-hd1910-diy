"""Read-only checks for one synchronized telemetry sample.

The caller owns command sequencing, sample/session continuity, timeouts and
recovery. Passing this check alone does not authorize any motion.
"""
import math


BUILD = "replica-0232-feetech-control.69"
PHASES = ("idle", "homing", "home", "enabling", "balance", "tracking", "stopping")
SERVO_IDS = frozenset(i + j for i in (10, 20, 30) for j in range(5))

# Experiment cutoffs, independent of firmware protections.
IDLE_MIN_V, ACTIVE_MIN_V, IDLE_BATTERY_V, MAX_V = 7.1, 7.0, 7.25, 8.4
WALK_MIN_V = 6.5  # Zero-speed Walk observation and head tracking only.
MAX_TEMP_C, MAX_TILT_DEG, MAX_AGE_MS = 50, 10, 100
IDLE_LOAD_LIMIT, ACTIVE_LOAD_LIMIT = 100, 500


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _num(x, name):
    _require(type(x) in (int, float) and math.isfinite(x), f"invalid {name}")
    return x


def _vector(x, size, name):
    _require(isinstance(x, (list, tuple)) and len(x) == size, f"invalid {name}")
    return [_num(v, name) for v in x]


def _age(x, name):
    _require(0 <= _num(x, name) < MAX_AGE_MS, f"stale {name}")


def _check_phase(b, n, safety, phase):
    torque = n["torque_enabled"]
    policy = b["policy_enabled"]
    _require(type(torque) is bool and type(policy) is bool and
             type(b["homed"]) is bool and type(safety["limp"]) is bool,
             "ambiguous mode flags")
    _require(n["torque_state_confirmed"] is torque and b["torque_off_pending"] is False,
             "unconfirmed or pending torque state")
    if phase == "idle":
        _require(not torque and safety["limp"] and not b["homed"], "not idle")
        hd = n["hd1910"]
        _require(hd["restore_pending"] is False and hd["temporary_gains_applied"] is False,
                 "temporary gains not cleared")
    elif phase != "homing":
        _require(torque and not safety["limp"] and b["homed"], "not holding")
    if phase in ("idle", "homing", "home"):
        _require(not policy, "unexpected active policy")
    elif phase in ("balance", "tracking"):
        _require(policy, "policy not active")
    if phase == "home":
        guard = b["home_start_guard"]
        _require(guard["ready"] is True and
                 0 <= _num(guard["max_joint_error_deg"], "HOME error") <=
                 min(5, _num(guard["joint_tolerance_deg"], "HOME tolerance")), "HOME not ready")


def _check_joints(joints, idle, minimum):
    load_limit = IDLE_LOAD_LIMIT if idle else ACTIVE_LOAD_LIMIT
    _require(isinstance(joints, list) and len(joints) == len(SERVO_IDS), "expected 15 joints")
    seen = set()
    for j in joints:
        i = j["id"]
        _require(type(i) is int and i in SERVO_IDS and i not in seen, "unexpected or duplicate ID")
        seen.add(i)
        _require(j["feedback_fresh"] is True and j["calibrated"] is True and
                 _num(j["consecutive_missing"], "misses") == 0, f"invalid feedback #{i}")
        _age(j["sample_age_ms"], f"joint #{i}")
        _require(minimum <= _num(j["volts"], "volts") <= MAX_V, f"voltage #{i}")
        _require(0 < _num(j["temperature_c"], "temperature") < MAX_TEMP_C, f"temperature #{i}")
        _require(abs(_num(j["load_raw"], "load")) < load_limit, f"load #{i}")
        _num(j["position_rad"], "position")
        speed = _num(j["speed_raw"], "speed")
        _require(not idle or abs(speed) <= 5, f"not still #{i}")


def verify_pose(b, s, h, phase, failed_reads):
    """Check busStatus, a subscribed state and health. Raise ValueError on rejection.

    failed_reads must be the unchanged integer baseline from this same session.
    homing admits the torque transition. enabling and stopping admit either
    policy state while requiring a homed, energized body.
    """
    try:
        _require(phase in PHASES, "unknown phase")
        _require(b["build"] == BUILD and b["mode"] == "motion" and
                 b["phase"] == "control" and b["startup_pose_ready"] is True,
                 "wrong build or controller not ready")
        n, safety = b["native"], s["safety"]
        _check_phase(b, n, safety, phase)
        errors = n["telemetry"]["failed_reads"]
        _require(type(failed_reads) is int and type(errors) is int and
                 errors == failed_reads >= 0 and b["last_cycle_error"] is None and
                 _num(h["bus"]["consecutive_errors"], "bus errors") == 0, "bus error")
        _require(b["fresh_sample"] is True and b["partial_sample"] is False and
                 b["all_joints_fresh"] is True and n["all_joints_fresh"] is True and
                 n["stale_joint_ids"] == [] and n["held_joint_ids"] == [] and
                 n["motion_enabled"] is True and n["calibration_complete"] is True,
                 "stale, held or uncalibrated joints")
        _age(n["sample_age_ms"], "bus")
        loop = h["control_loop"]
        _require(h["healthy"] is True, f"controller healthy={h['healthy']!r}")
        target = _num(loop["target_hz"], "target Hz")
        achieved = _num(loop["achieved_hz"], "achieved Hz")
        _require(target == 50, f"controller target {target} Hz, expected 50 Hz")
        _require(49 <= achieved <= 51, f"controller achieved {achieved} Hz, expected 49–51 Hz")
        _age(loop["last_tick_age_ms"], "loop")
        idle = phase == "idle"
        active_min = WALK_MIN_V if phase in ("balance", "tracking") else ACTIVE_MIN_V
        battery_min = IDLE_BATTERY_V if idle else active_min
        _require(battery_min <= _num(h["battery"]["volts"], "battery") <= MAX_V, "battery voltage")
        _require(0 < _num(h["motors"]["max_c"], "max temperature") < MAX_TEMP_C, "hot motor")
        _check_joints(n["joints"], idle, IDLE_MIN_V if idle else active_min)
        _require(n["imu_mount_verified"] is True and n["imu_ready"] is True and
                 _num(n["imu_status"], "IMU status") == 0 and h["imu"]["ready"] is True and
                 _num(h["imu"]["consecutive_stale_blocks"], "IMU blocks") == 0, "IMU fault")
        # This legacy bus IMU can report only a bound on sample age.
        imu_age = n["imu_age_ms"]
        _age(n["imu_age_upper_bound_ms"] if imu_age is None else imu_age, "IMU")
        _require(safety["fallen"] is False and safety["picked_up"] is False, "fall or lifted")
        gravity = _vector(safety["gravity"], 3, "gravity")
        tilt = math.degrees(math.atan2(math.hypot(*gravity[:2]), -gravity[2]))
        limit = min(MAX_TILT_DEG, _num(b["home_start_guard"]["tilt_tolerance_deg"], "tilt limit"))
        _require(.95 <= math.hypot(*gravity) <= 1.05 and tilt <= limit and
                 0 <= _num(b["home_start_guard"]["tilt_deg"], "tilt") <= limit, "body tilt")
        for name in ("requested", "applied"):
            _require(not any(_vector(s["move"][name], 3, name)), f"nonzero move {name}")
        head = _vector(s["head"], 4, "head")
        # neck pitch, head pitch, head yaw, head roll. These are intents, not encoders.
        bounds = (.003, .003, .035, .003) if phase in ("tracking", "stopping") else (.002,) * 4
        _require(all(abs(x) <= lim for x, lim in zip(head, bounds)), "head command")
    except (KeyError, TypeError, IndexError, OverflowError) as exc:
        raise ValueError(f"malformed pose sample: {exc}") from exc

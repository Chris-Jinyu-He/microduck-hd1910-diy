"""Read-only VelStand replay gate. No actuator, network, or implicit timer.

Supply synchronized, fresh busStatus/state/health samples at ~10 Hz. A True
result applies only to that sample. A missing next sample permits no output.
The caller must stop on input loss even if this code is never called again.
"""
from .pose_gate import _num, _require, verify_pose


VELSTAND_SHA256 = "1cbf8730eadd75a5704332c9f3c10f60bfa9412135b907831c9dbd731ce1795f"
STABLE_S, TRACK_S, MAX_GAP_S = 10.0, 3.0, 0.15


def _counter(value, name):
    _require(type(value) is int and value >= 0, f"invalid {name}")
    return value


class BalanceWindow:
    """Observe one controller run, then admit up to three seconds of previews.

    failed_reads is the error count from preflight, before observation starts.
    run_id identifies the controller process, e.g. systemd InvocationID.
    """

    def __init__(self, failed_reads):
        self.failed_reads = _counter(failed_reads, "failed_reads")
        self.stopped = False
        self._first = self._last = self._tracking_since = None

    @property
    def tracking(self):
        return not self.stopped and self._tracking_since is not None

    def push(self, b, s, h, now, *, run_id):
        """Use monotonic seconds. Return False while settling, True in window.

        A fault or expiration raises ValueError and permanently ends this trial.
        """
        _require(not self.stopped, "trial stopped")
        try:
            return self._push(b, s, h, now, run_id)
        except (ValueError, KeyError, TypeError, IndexError, OverflowError) as exc:
            self.stopped = True
            raise ValueError(f"trial stopped: {exc}") from exc

    def _push(self, b, s, h, now, run_id):
        _require(_num(now, "monotonic time") >= 0, "negative time")
        _require(type(run_id) is str and run_id.strip(), "invalid run ID")
        tracking = self._tracking_since is not None
        if tracking:
            _require(now - self._tracking_since < TRACK_S, "tracking expired")
        verify_pose(b, s, h, "tracking" if tracking else "balance", self.failed_reads)
        _require(s["policy"] == "walk" and b["active_model"]["sha256"] == VELSTAND_SHA256,
                 "wrong policy or model")
        loop = h["control_loop"]
        cycle = _counter(b["cycle"], "bus cycle")
        ticks = _counter(loop["ticks"], "controller ticks")
        missed = _counter(loop["missed"], "missed ticks")
        stale = _counter(h["imu"]["stale_blocks"], "stale IMU blocks")
        if self._first is None:
            self._baseline = (run_id, missed, stale)
            self._first = (now, cycle, ticks)
        else:
            _require((run_id, missed, stale) == self._baseline,
                     "run changed, missed tick or stale IMU")
            last, old_cycle, old_ticks = self._last
            _require(0 < now - last <= MAX_GAP_S, "sample gap or time reversal")
            _require(cycle > old_cycle and ticks > old_ticks, "stale or reset controller")
            self._check_progress(self._last, now, cycle, ticks)
            self._check_progress(self._first, now, cycle, ticks)
        self._last = (now, cycle, ticks)
        start, c0, t0 = self._first
        if not tracking and now - start >= STABLE_S and min(cycle - c0, ticks - t0) >= 49 * STABLE_S:
            self._tracking_since = now
        return self._tracking_since is not None

    @staticmethod
    def _check_progress(previous, now, cycle, ticks):
        # Allow two cycles of timestamp/telemetry skew, never a reset or stall.
        t0, c0, n0 = previous
        elapsed = now - t0
        for delta in (cycle - c0, ticks - n0):
            _require(49 * elapsed - 2 <= delta <= 51 * elapsed + 2,
                     "controller clocks discontinuous")

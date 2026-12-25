"""Replay synchronized VelStand samples with vision, never actuate or open a socket."""
from .balance_window import BalanceWindow
from .gaze import Gaze, check, number


class BalancedGaze:
    """Preview for one trial. None = no new visual result. Errors latch until disposal.

    Feed every telemetry sample with monotonic and Unix clocks from the host.
    Attach a row only for a new image. No background timer and no held commands.
    A caller must discard all outputs immediately on stalled/terminated input.
    """

    def __init__(self, failed_reads, *, source="camera", remote=True):
        self.window = BalanceWindow(failed_reads)
        self.vision = Gaze(source=source, remote=remote)
        self.stopped = False
        self.last_seen = None
        self.clock_delta = None

    def push(self, bus, state, health, mono, unix, *, run_id, image=None):
        """Return a *numerical* four-axis head intent in radians on new frames only."""
        check(not self.stopped, "trial stopped")
        try:
            delta = number(unix) - number(mono)
            if self.clock_delta is None:
                self.clock_delta = delta
            check(abs(delta-self.clock_delta) < .05, "clock changed")
            if not self.window.push(bus, state, health, mono, run_id=run_id):
                return None
            check(self.last_seen is None or mono-self.last_seen < .38, "image stalled")
            if image is None:
                check(self.last_seen is not None, "no target at balance gate")
                check(unix-self.vision.last[0]/1000 < .4, "image expired")
                return None
            yaw = self.vision.push(image, unix)
            check(not self.vision.stopped, "vision stopped")
            self.last_seen = mono
            return (0., 0., yaw, 0.)
        except (ValueError, TypeError, KeyError, IndexError, OverflowError) as exc:
            self.stopped = True
            self.vision.stop(str(exc))
            raise ValueError(f"preview halted: {exc}") from exc

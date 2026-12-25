"""Mac-local records for one follow attempt. Never serialize whole input objects."""
import csv
from datetime import datetime
import json
import math
from pathlib import Path
import secrets
import time


def _get(obj, *path):
    """An interrupted trial can have incomplete telemetry or no camera frame."""
    for key in path:
        if isinstance(obj, dict):
            obj = obj.get(key)
        elif isinstance(obj, (list, tuple)) and isinstance(key, int) and key < len(obj):
            obj = obj[key]
        else:
            return None
    return obj


def _number(value, scale=1):
    if type(value) not in (int, float) or not -1e20 < value < 1e20:
        return None
    return round(value * scale, 6)


def _flag(value):
    return int(value) if type(value) is bool else None


def _stamp():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def _new_directory(root):
    parent = root
    for part in ("results", "follow"):
        parent = parent / part
        parent.mkdir(mode=0o700, exist_ok=True)
        if parent.is_symlink():
            raise OSError("拒绝写入符号链接目录")
    prefix = datetime.now().strftime("%Y%m%d-%H%M%S-")
    for _ in range(8):
        directory = parent / (prefix + secrets.token_hex(4))
        try:
            directory.mkdir(mode=0o700)
        except FileExistsError:
            continue
        return directory
    raise FileExistsError("无法创建独立的跟随记录目录")


class TrialLog:
    """One writer per trial. Blank CSV fields mean unknown or not applicable."""

    def __init__(self, root: Path):
        root = Path(root).resolve()
        self.directory = _new_directory(root)
        self.relative = self.directory.relative_to(root).as_posix()
        self.started_at = _stamp()
        self._start = time.monotonic()
        self.samples = self.replies = 0
        self.peak_deg = 0.
        self._closed = False
        # Leave an explicit incomplete record if the application is killed.
        self._summary("incomplete", "", "unknown", None)
        self._file = (self.directory / "samples.csv").open(
            "x", newline="", encoding="utf-8", buffering=1)
        self._csv = csv.writer(self._file)
        try:
            self._csv.writerow((
                "timestamp", "elapsed_s", "poll_seq", "tracking", "replies", "peak_deg",
                "ack_yaw_deg", "head_intent_deg", "servo32_deg", "battery_v", "servo32_v",
                "servo32_temp_c", "servo32_load_raw", "servo32_fresh", "tilt_deg", "control_hz",
                "failed_reads", "imu_ready", "frame_seq", "captured_ms", "locked", "stable_frames",
                "hits", "missed", "confidence", "radius_px", "observed_x_px", "observed_y_px",
                "predicted_x_px", "predicted_y_px", "processing_ms",
            ))
        except Exception:
            self._file.close()
            raise

    def record(self, row, vision, *, active, count, peak, sent_yaw=None):
        """Log a poll and its matched frame. Only acknowledged outputs set sent_yaw."""
        native = _get(row, "bus", "native")
        joints = _get(native, "joints")
        yaw = None
        if isinstance(joints, (list, tuple)):
            yaw = next((j for j in joints if _get(j, "id") == 32), None)
        fresh = _flag(_get(yaw, "feedback_fresh"))
        degrees = math.degrees(1.)
        # The intent/angle are sampled *before* this tick's output. A blank
        # acknowledgement differs from an acknowledged zero command.
        replies = _number(count)
        peak_deg = _number(peak)
        self._csv.writerow((
            _stamp(), round(time.monotonic() - self._start, 6), _number(_get(row, "seq")),
            _flag(active), replies, peak_deg, _number(sent_yaw, degrees),
            _number(_get(row, "state", "head", 2), degrees),
            _number(_get(yaw, "position_rad"), degrees) if fresh else None,
            _number(_get(row, "health", "battery", "volts")), _number(_get(yaw, "volts")),
            _number(_get(yaw, "temperature_c")), _number(_get(yaw, "load_raw")), fresh,
            _number(_get(row, "bus", "home_start_guard", "tilt_deg")),
            _number(_get(row, "health", "control_loop", "achieved_hz")),
            _number(_get(native, "telemetry", "failed_reads")),
            _flag(_get(row, "health", "imu", "ready")),
            _number(_get(vision, "seq")), _number(_get(vision, "captured_ms")),
            _flag(_get(vision, "locked")), _number(_get(vision, "stable")),
            _number(_get(vision, "hits")), _number(_get(vision, "missed")),
            _number(_get(vision, "detection", "confidence")),
            _number(_get(vision, "detection", "radius")),
            _number(_get(vision, "frame_xy", 0)), _number(_get(vision, "frame_xy", 1)),
            # JEPA predicts on 64x64. The 1x tracking view uses 128x128.
            _number(_get(vision, "pred", 0), 2), _number(_get(vision, "pred", 1), 2),
            _number(_get(vision, "processing_ms")),
        ))
        self.samples += 1
        self.replies = max(self.replies, replies or 0)
        self.peak_deg = max(self.peak_deg, peak_deg or 0.)

    def _summary(self, outcome, message, neutral, finished_at):
        data = dict(started_at=self.started_at, finished_at=finished_at,
                    elapsed_s=round(time.monotonic() - self._start, 6),
                    outcome=outcome, message=message, neutral=neutral,
                    samples=self.samples, replies=self.replies, peak_deg=self.peak_deg)
        temp = self.directory / "summary.tmp"
        with temp.open("x", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
        temp.replace(self.directory / "summary.json")

    def finish(self, outcome, message, *, neutral):
        """Save the final result once. Pass only a human-readable status as message."""
        if self._closed:
            return
        self._file.close()
        self._summary(outcome, message, neutral, _stamp())
        self._closed = True

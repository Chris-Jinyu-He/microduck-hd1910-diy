"""One acknowledged head-yaw stream. The caller owns explicit operator consent."""
import math
import time

from .balanced_gaze import BalancedGaze
from .gaze import Gaze, check


def target(row, source, now):
    g = Gaze(source=source, remote=False)
    g.push(row, now)
    check(abs(row["frame_xy"][0]-64) > 5, "白圆已居中，无需转头")
    return row["selection"]


def follow(link, baseline, selection, frame, show, cancelled, *, source="camera", record=None):
    """Process telemetry at 10 Hz. Send a new offset only on a new vision frame."""
    check(source in ("camera", "demo"), "unknown image source")
    logic = BalancedGaze(baseline["errors"], source=source, remote=False)
    start = time.monotonic()
    tick = start
    opened = last_frame = None
    writes = 0
    peak = 0.
    while True:
        time.sleep(max(0., tick-time.monotonic()))
        tick += .10
        check(not cancelled(), "操作员结束跟随")
        sample = link.request("poll", timeout=5. if not writes and opened is None and logic.clock_delta is None else .14)
        mono = sample["now"]
        check(sample["run"] == baseline["run"], "robotd 已重启")
        check(time.monotonic()-start < 17., "试验超时")
        if logic.clock_delta is None:
            tick = time.monotonic()+.10
        if sample["ready"] and opened is None:
            opened = mono
        if opened is not None and mono-opened >= 2.75:
            break  # allow time to check the final neutral readback before the hard cutoff
        row = frame(mono, opened)
        now = time.time()
        check(row and row.get("selection") == selection, "目标被清除或更换")
        check(row.get("locked") is True and row.get("detection") and row.get("pred")
              and row.get("missed") == 0 and row.get("losses") == 0
              and row.get("remote") is False and row.get("source") == source
              and 0 <= now-row["captured_ms"]/1000 < .4 and 0 <= now-row["received"] < .32,
              "画面不连续或白圆丢失")
        if opened is None:
            target(row, source, now)
        new_frame = opened is not None and last_frame != row["seq"]
        command = logic.push(sample["bus"], sample["state"], sample["health"], mono, now,
                             run_id=sample["run"], image=row if new_frame else None)
        check(bool(sample["ready"]) == logic.window.tracking,
              "主机与接收端时序不一致")
        yaw = None
        if command is not None:
            check(not cancelled(), "操作员结束跟随")
            yaw = command[2]
            link.request("yaw", timeout=.09, seq=sample["seq"], yaw=yaw)
            last_frame = row["seq"]
            writes += 1
            peak = max(peak, abs(math.degrees(yaw)))
        show(sample, opened is not None, writes, peak)
        if record is not None:
            record(sample, row, active=opened is not None, count=writes,
                   peak=peak, sent_yaw=yaw)
    check(writes > 0, "没有有效的偏航输出")
    return writes, peak

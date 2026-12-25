"""Single-selection yaw preview, no controller, network, camera or actuator I/O."""
import math
import uuid

LIMIT_DEG = 1.9
RATE_DEG_S = 1.75
DEADBAND_PX = 5
WINDOW_S = 3.0


def check(ok, message):
    if not ok:
        raise ValueError(message)


def number(x):
    check(type(x) in (float, int) and math.isfinite(x), "无效数值")
    return x


class Gaze:
    """Yaw only. Positive is left. A stop invalidates the whole selection."""

    def __init__(self, *, source="camera", remote=True):
        check((source, remote) in (("camera", True), ("camera", False), ("demo", False)),
              "来源无效")
        self.source, self.remote = source, remote
        self.last = None
        self.selection = self.initial = self.start_ms = None
        self.yaw = 0.
        self.stopped = False
        self.status = "等待点选"

    def stop(self, reason):
        self.yaw, self.stopped, self.status = 0., True, reason

    def push(self, row, now):
        """Return a bounded yaw intent in radians. On invalid data discard it."""
        if self.stopped:
            raise ValueError(self.status)
        try:
            self._push(row, now)
        except (KeyError, IndexError, TypeError, AttributeError, ValueError, OverflowError) as exc:
            self.stop("已停止 · " + str(exc))
            raise ValueError(self.status) from exc
        return math.radians(self.yaw)

    def _push(self, row, now):
        check(row["remote"] is self.remote and row["source"] == self.source, "画面来源变化")
        check(row["rotation"] == 270 and (row["zoom"], row["left"], row["top"]) == (100, 0, 0),
              "仅支持 270° 和 1×")
        sid = row["selection"]
        ident = uuid.UUID(sid)
        check(ident.version == 4 and str(ident) == sid, "点选标识无效")
        stamp = row["captured_ms"]
        check(type(stamp) is int and 0 <= number(now)-number(row["received"]) < .32
              and stamp / 1000 <= row["received"] and 0 <= now-stamp/1000 < .4, "画面过期")
        check(row["locked"] is True and row["missed"] == 0 and row["losses"] == 0
              and row["detection"] and row["pred"] and row["frame_xy"], "目标或预测丢失")
        counts = tuple(row[k] for k in ("seq", "received_frames", "hits"))
        check(all(type(c) is int and c >= 0 for c in counts) and counts[1] == counts[2] > 0,
              "检测中断")
        d = row["detection"]
        x, y = map(number, row["frame_xy"])
        fx, fy = (2*number(a) for a in row["pred"])
        radius = number(d["radius"])
        check((x, y) == (d["x"], d["y"]) and 0 <= fx < 128 and 0 <= fy < 128, "坐标无效")
        check(4 <= radius <= 17 and .8 <= number(d["confidence"]) <= 1 and
              len(d["color"]) == 3 and all(160 <= number(a) <= 255 for a in d["color"]),
              "白圆特征不可靠")
        # Reserve vertical headroom as yaw can also displace the image vertically.
        check(min(x, 128-x) > radius+2 and min(y, 128-y) > radius+9 and
              min(fx, 128-fx, fy, 128-fy) > radius+2, "白圆太靠边")
        check(abs(fx-x) < 10 and abs(fy-y) < 10, "预测偏差过大")
        dx, future = x-64, fx-64
        if self.last is None:
            check(number(row["stable"]) >= 4 and 0 <= number(row["speed"]) < 3, "目标尚未稳定")
            self.initial = (dx, y, radius)
            self.start_ms, self.selection = stamp, sid
            dt = .2
        else:
            prev_ms, prev_counts, px, py = self.last
            dt = (stamp-prev_ms)/1000
            check(sid == self.selection and all(a == b+1 for a, b in zip(counts, prev_counts))
                  and 0 < dt < .38, "换点或帧中断")
            orig_dx, oy, r = self.initial
            check(abs(dx) <= abs(orig_dx)+2 and abs(y-oy) < 8 and .72 < radius/r < 1.3
                  and math.hypot(x-px, y-py) < 6, "目标跳变或偏离")
        age = (stamp-self.start_ms)/1000
        if age >= WINDOW_S:
            self.stop("预览结束 · 重新点选可再试")
            return
        self.last = (stamp, counts, x, y)
        # This is a preview of an absolute offset. Hold when centred, without
        # dropping the existing offset. Reserve the end of the window for return.
        if abs(dx) > DEADBAND_PX:
            check(dx*future > 0 and dx*self.initial[0] > 0, "方向不一致")
            err = .7*dx + .3*future
            step = min(.35, RATE_DEG_S*dt, .045*abs(err))
            self.yaw -= math.copysign(step, err)
            self.status = "向右跟随" if dx > 0 else "向左跟随"
        else:
            self.status = "居中保持"
        bound = min(LIMIT_DEG, (WINDOW_S-age)*RATE_DEG_S)
        if bound < LIMIT_DEG:
            self.status = "回中预览"
        self.yaw = min(bound, max(-bound, self.yaw))


class Preview:
    """One preview per point selection, including when the detector re-locks."""
    def __init__(self):
        self.gaze = None

    def update(self, row, now):
        if self.gaze is None:
            if row.get("rotation") != 270 or row.get("zoom") != 100:
                return "仅支持 270° 和 1×", 0.
            if not row.get("detection"):
                return "请让完整白圆入镜后点选", 0.
            d = row["detection"]
            if min(d["y"], 128-d["y"]) <= d["radius"]+9 or min(d["x"], 128-d["x"]) <= d["radius"]+2:
                return "白圆太靠边 · 请将目标移入画面", 0.
            if row.get("stable", 0) < 4 or not row.get("pred"):
                return "等待连续 4 帧稳定", 0.
            self.gaze = Gaze(source=row["source"], remote=row["remote"])
        if not self.gaze.stopped:
            try:
                self.gaze.push(row, now)
            except ValueError:
                pass  # push latched the stop reason and cleared the preview.
        return self.gaze.status, round(self.gaze.yaw, 3)

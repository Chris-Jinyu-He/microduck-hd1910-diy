"""Local single-trial controller shared by the Mac page and the terminal."""
import math
import secrets
import threading
import time

from .balance_window import VELSTAND_SHA256
from .follow import follow, target
from .mac_link import Link, baseline_for, display
from .pose_gate import verify_pose, WALK_MIN_V, MAX_V
from .trial_log import TrialLog


class Refused(ValueError):
    def __init__(self, reason, log=""):
        super().__init__(reason)
        self.log = log


def preflight(sample, baseline):
    """An early explanation. Both ends still check the entire live window."""
    b, s, h = sample["bus"], sample["state"], sample["health"]
    if display(sample)["mode"] != "Walk":
        return "需要零速度 Walk，控制台不会自动上力或启动步态。"
    if b.get("active_model", {}).get("sha256") != VELSTAND_SHA256:
        return "当前步态模型与已验证的 VelStand 不符。"
    if h["cpu_throttle"]["level"] != 0 or not 0 < h["cpu_temp_c"] < 80:
        return "主板温度或降频状态异常。"
    if baseline_for(sample) != baseline:
        return "总线出错或主程序已经重启。"
    try:
        verify_pose(b, s, h, "balance", baseline["errors"])
    except ValueError as exc:
        problem = str(exc)
        if problem.startswith(("voltage #", "battery voltage")):
            return f"电池或舵机电压超出 {WALK_MIN_V}–{MAX_V} V 范围（{problem}）。"
        return "平衡检查未通过 · " + problem
    return ""


class Console:
    def __init__(self, server, root, *, link_factory=Link):
        self.server, self.root = server, root
        self.link_factory = link_factory
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.RLock()
        self.halt = threading.Event()
        self.cancel = threading.Event()
        self.reader = self.trial = None
        self.running = self.connecting = self.closing = False
        self.latest = self.before = self.log = None
        self.last = 0.
        self.phase, self.message = "只读", "等待连接机器鸭。"
        self.fault = ""
        self.used = set()
        self.replies, self.peak = 0, 0.
        self.video_dir = None

    def _live(self):
        return self.latest is not None and time.monotonic()-self.last < 2.5

    def _reason(self, image):
        if self.closing:
            return "控制台已退出。"
        if self.running:
            return "正在执行本轮。"
        if self.fault:
            return self.fault
        if not self._live():
            return "正在连接…" if self.connecting else "请先连接机器鸭。"
        try:
            blocked = preflight(self.latest, self.before)
            if blocked:
                return blocked
            if not image or not image.get("selection"):
                return "连接相机后，点选偏离中线的完整白圆。"
            if image["selection"] in self.used:
                return "本次点选已结束，请重新点选白圆。"
            target(image, "camera", time.time())
        except (ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError) as exc:
            return "暂不能跟随 · " + str(exc)[:120]
        return ""

    def status(self):
        with self.lock:
            image = self.server.summary
            row = self.latest if self._live() else None
            data = display(row) if row else {"connected": False}
            voltage = None
            if row:
                voltage = next((j.get("volts") for j in row["bus"]["native"]["joints"]
                                if j["id"] == 32 and j["feedback_fresh"]), None)
            reason = self._reason(image)
            return dict(data, token=self.token, running=self.running, connecting=self.connecting,
                        ready=not reason, reason=reason, phase=self.phase, message=self.message,
                        selection=image.get("selection"), fault=bool(self.fault),
                        yaw_volts=voltage, log=self.log.relative if self.log else "",
                        samples=self.log.samples if self.log else 0,
                        replies=self.replies, peak_deg=self.peak)

    def update(self, sample):
        data = display(sample)
        baseline = baseline_for(sample)
        if any(isinstance(x, float) and not math.isfinite(x) for x in data.values()):
            raise ValueError("遥测数值无效")
        with self.lock:
            if self.before is None:
                self.before = baseline
            if self.before != baseline:
                self.fault = "本次会话有新增总线错误或主程序重启。请排查后重新启动控制台。"
            self.latest, self.last = sample, time.monotonic()

    def connect(self):
        with self.lock:
            if self.running or self.closing:
                raise Refused("当前无法切换连接。")
            if self.reader and self.reader.is_alive():
                return
            self.halt.clear()
            self.connecting = True
            self.phase, self.message = "只读", "正在检查 SSH 连接…"
            self.reader = threading.Thread(target=self._observe, daemon=True)
            self.reader.start()

    def _observe(self):
        link = None
        try:
            link = self.link_factory()
            while not self.halt.is_set():
                sample = link.request("poll", timeout=5 if self.latest is None else 1.5)
                self.update(sample)
                with self.lock:
                    self.connecting = False
                    if not self.running:
                        self.message = self.fault or "正在读取机器鸭状态，尚未发送运动指令。"
                if self.halt.wait(.8):
                    break
        except Exception as exc:
            with self.lock:
                self.latest = None
                self.message = "读取失败 · " + str(exc)[:180]
                if self.before is not None:
                    self.fault = "连接中断。请检查供电和通信后重新启动控制台。"
        finally:
            if link:
                try:
                    link.close()
                except Exception as exc:
                    with self.lock:
                        self.fault = "只读连接未正常关闭 · " + str(exc)[:120]
            with self.lock:
                self.connecting = False

    def _join_reader(self):
        self.halt.set()
        if self.reader:
            self.reader.join(7)
            if self.reader.is_alive():
                raise RuntimeError("后台读取尚未结束")

    def start(self, selection, record_video=False):
        with self.lock:
            if self.running or self.closing:
                raise Refused("已有跟随任务或控制台正在退出。")
            image = self.server.summary
            if not selection or selection != image.get("selection") or selection in self.used:
                raise Refused("目标已变化或本次点选已用过，请重新点选。")
            reason = self._reason(image)
            self.used.add(selection)
            self.log = log = TrialLog(self.root)
            self.video_dir = log.directory if record_video else None
            self.peak, self.replies = 0., 0
            if reason:
                self.phase, self.message = "已拦截", reason
                if self._live():
                    log.record(self.latest, image, active=False, count=0, peak=0.)
                log.finish("blocked", reason, neutral="未发送")
                raise Refused(reason, log.relative)
            self.running = True
            self.cancel.clear()
            self.halt.set()
            self.phase, self.message = "观察", "开始 10 秒零速度平衡检查。"
            self.trial = threading.Thread(target=self._run, args=(selection, self.before, log))
            self.trial.start()
            return self.status()

    def stop(self):
        with self.lock:
            # A stop can reach this threaded server before the corresponding start.
            current = self.server.summary.get("selection")
            if current:
                self.used.add(current)
            if self.running:
                self.cancel.set()
                self.phase, self.message = "停止中", "已请求中止，正在核对偏航指令。"

    def shutdown(self):
        with self.lock:
            self.closing = True
            self.stop()
        if self.trial:
            self.trial.join()
        self._join_reader()

    def _show(self, row, active, count, peak):
        self.update(row)
        with self.lock:
            self.replies, self.peak = count, peak
            if self.fault:
                raise ValueError(self.fault)
            if not self.cancel.is_set():
                self.phase = "跟随" if active else "观察"
                self.message = (f"已收到 {count} 次回执，峰值 {peak:.2f}°" if active else
                                f"零速度平衡检查 · {min((row['seq']-1)/10,10.):.1f} / 10 秒")

    def _run(self, selection, baseline, log):
        link = None
        outcome, message = "aborted", "跟随中止"
        neutral = "未发送"
        try:
            self._join_reader()
            with self.lock:
                if self.cancel.is_set():
                    raise ValueError("操作员已取消")
                if self.fault or not self._live() or baseline_for(self.latest) != baseline:
                    raise ValueError(self.fault or "连接或总线状态已改变")
                if target(self.server.summary, "camera", time.time()) != selection:
                    raise ValueError("目标已变化")
            link = self.link_factory(baseline)
            neutral = "未确认"
            follow(link, baseline, selection, lambda *_: self.server.summary, self._show,
                   self.cancel.is_set, record=log.record)
            outcome, message = "completed", "跟随完成"
        except Exception as exc:
            if self.cancel.is_set() and "操作员" in str(exc):
                outcome, message = "stopped", "操作员已停止"
            else:
                message = "已中止 · " + str(exc)[:180]
        finally:
            if link:
                try:
                    # A failed peer may already have closed. Never infer a
                    # successful neutral readback just from a dead connection.
                    closed = link.closed
                    link.close()
                    if not closed:
                        neutral = "偏航指令已归零" if self.replies else "无待撤回的偏航"
                except Exception as exc:
                    outcome, message, neutral = "aborted", "回中通信异常 · " + str(exc)[:140], "未确认"
            if neutral == "未确认":
                message += "。回中未确认，请现场核对。"
            try:
                log.finish(outcome, message, neutral=neutral)
            except Exception as exc:
                message += "。数据保存异常 · " + str(exc)[:110]
                outcome = "aborted"
            with self.lock:
                if outcome == "aborted":
                    self.fault = "本轮异常，请检查设备后重新启动控制台。"
                self.phase = {"completed":"已结束", "stopped":"已停止", "aborted":"已中止"}[outcome]
                self.message = message + " · " + neutral + "。请核对实际头部姿态。"
                self.latest = None
                self.running = False
                print(self.message, log.relative, flush=True)

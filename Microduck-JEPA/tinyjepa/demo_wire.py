"""In-memory fixtures over a subprocess pipe. Never opens SSH or a device."""
import sys
import time

from .mac_link import Link, peer_source


def fake_argv(baseline, failure=None):
    # Exercise exactly the peer source used for SSH, with a fake daemon.
    fixture = """
from tests.test_balance_window import telemetry
class Fake:
    yaw = 0.
    count = 0
    def sample(self):
        self.count += 1
        b, s, h = telemetry(self.count)
        h.update(cpu_temp_c=54., cpu_throttle={"level":0})
        s["head"][2] = self.yaw
        if failure == "bus" and self.count > 106:
            b["native"]["telemetry"]["failed_reads"] += 1
        return b, s, h, "simulation"
    def state(self):
        return {"head":[0., 0., self.yaw, 0.]}
    def set_yaw(self, yaw):
        self.yaw = yaw
robot = Fake()
serve_peer(robot, baseline)
if robot.yaw != 0.:
    sys.exit(12)
"""
    code = peer_source()+f"\nbaseline={baseline!r}\nfailure={failure!r}\n"+fixture
    return [sys.executable, "-B", "-u", "-c", code]


def demo(show):
    from board import benchmark
    from gaze_replay import simulate
    from .follow import follow
    rows = []
    model, _ = benchmark.open_model(benchmark.MODELS / "tiny_jepa.onnx")
    simulate(model, 9, collect=rows)
    baseline = dict(run="simulation", errors=7)
    def frame(mono, opened):
        i = 0 if opened is None else int(round((mono-opened)*10))//2
        row = dict(rows[3+i])
        stamp = time.time()
        row.update(received=stamp, captured_ms=int(stamp*1000)-15)
        return row
    link = Link(simulation=fake_argv(baseline))
    try:
        result = follow(link, baseline, rows[3]["selection"], frame, show,
                        lambda: False, source="demo")
    finally:
        link.close()
    if link.proc.returncode != 0:
        raise RuntimeError("模拟接收端没有完成回中")
    return result

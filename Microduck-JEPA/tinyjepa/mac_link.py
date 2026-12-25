"""Mac transport. One stdio session per monitoring or bounded tracking run."""
import json
import math
import os
from pathlib import Path
import select
import shlex
import subprocess
import time

from .connection import connection

ROOT = Path(__file__).resolve().parent
MODEL = "28d3e15630fd2487a3e33a6229ffe885d102a13d7862f27972a79366bc2e81ef"


def peer_source():
    """Ship only stdlib code in the SSH command. No install or disk write."""
    files = ("pose_gate.py", "balance_window.py", "duck_relay.py")
    return "\n".join(line for name in files for line in (ROOT/name).read_text().splitlines()
                     if not line.startswith(("from .pose_gate import ", "from .balance_window import ")))


def ssh_args(baseline, cfg=None):
    if baseline is not None:
        if set(baseline) != {"run", "errors"} or type(baseline["run"]) is not str or type(baseline["errors"]) is not int:
            raise ValueError("invalid baseline")
    cfg = cfg or connection()
    code = peer_source() + f"\non_duck({baseline!r}, {cfg.expected_hostname!r})\n"
    return cfg.remote('exec python3 -IuB -c ' + shlex.quote(code), batch=True)


class Link:
    def __init__(self, baseline=None, *, simulation=None):
        if simulation is None:
            cfg = connection()
            if not cfg.connected():
                raise ConnectionError("未连接，请双击「连接机器鸭.command」并保留登录窗口")
            argv = ssh_args(baseline, cfg)
        else:
            argv = simulation
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        self.buffer = bytearray()
        self.closed = False

    def request(self, op, timeout=.14, **data):
        if self.closed:
            raise ConnectionError("连接已关闭")
        msg = (json.dumps(dict(op=op, **data), allow_nan=False)+"\n").encode()
        until = time.monotonic()+timeout
        if self.proc.stdin.write(msg) != len(msg):
            raise ConnectionError("指令发送不完整")
        while b"\n" not in self.buffer:
            left = until-time.monotonic()
            if left <= 0 or not select.select([self.proc.stdout], [], [], left)[0]:
                raise TimeoutError("SSH 回包超时")
            block = os.read(self.proc.stdout.fileno(), 65536)
            if not block:
                raise ConnectionError("SSH 已断开")
            self.buffer.extend(block)
            if len(self.buffer) > 1024*1024:
                raise ValueError("回包过长")
        raw, _, self.buffer = self.buffer.partition(b"\n")
        response = json.loads(raw)
        if response.get("closed"):
            self.closed = True
            if response.get("error"):
                raise RuntimeError(response["error"])
        if op == "close" and not response.get("closed"):
            raise RuntimeError("连接结束未获确认")
        if op == "yaw" and (response.get("accepted_yaw") != data["yaw"] or response.get("seq") != data["seq"]):
            raise RuntimeError("头部意图回执不匹配")
        return response

    def close(self):
        try:
            if not self.closed:
                self.request("close", timeout=.8)
        finally:
            self.closed = True
            self.proc.stdin.close()
            try:
                self.proc.wait(timeout=1.)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                self.proc.wait(timeout=2.)
            self.proc.stdout.close()


def display(sample):
    b, h, s = sample["bus"], sample["health"], sample["state"]
    n = b["native"]
    mode = "过渡中"
    if n["torque_enabled"] is n["torque_state_confirmed"] is False and s["safety"]["limp"]:
        mode = "卸力"
    elif n["torque_enabled"] is n["torque_state_confirmed"] is True:
        mode = "Walk" if b["policy_enabled"] and s["policy"] == "walk" else (
            "HOME" if b["homed"] and not b["policy_enabled"] else "上力")
    joint = next((j for j in n["joints"] if j["id"] == 32 and j["feedback_fresh"]), None)
    return dict(connected=True, mode=mode, failed_reads=n["telemetry"]["failed_reads"],
                volts=h["battery"]["volts"], max_c=h["motors"]["max_c"],
                hz=h["control_loop"]["achieved_hz"], head_deg=math.degrees(s["head"][2]),
                measured_deg=math.degrees(joint["position_rad"]) if joint else None)


def baseline_for(sample):
    return dict(run=sample["run"], errors=sample["bus"]["native"]["telemetry"]["failed_reads"])

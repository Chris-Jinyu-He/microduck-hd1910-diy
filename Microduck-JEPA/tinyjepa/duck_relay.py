"""Ephemeral SSH peer. No service, listening port, file or privilege changes."""
import json
import math
import os
import signal
import socket
import struct
import sys
import time

from .balance_window import BalanceWindow
from .pose_gate import BUILD

LIMIT = math.radians(1.9)
EPS = .0002  # head intent comparison, in radians


def require(ok, why):
    if not ok:
        raise ValueError(why)


class Daemon:
    """Pin each transaction to the same Linux daemon, even during a restart."""
    def __init__(self):
        self.peer = None

    def call(self, method, params=None):
        require(method in ("robot.health", "robot.busStatus", "robot.subscribe", "robot.head"),
                "unknown method")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(.12)
            sock.connect("/run/robotd.sock")
            pid, uid, gid = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if self.peer is None:
                with open("/proc/sys/kernel/random/boot_id") as f:
                    self.peer = f.read().strip() + "/" + str(pid)
            require(self.peer.endswith("/"+str(pid)), "robotd restarted")
            req = dict(jsonrpc="2.0", id=1, method=method, params=params or {})
            sock.sendall((json.dumps(req, allow_nan=False)+"\n").encode())
            with sock.makefile("rb") as wire:
                for _ in range(5):
                    msg = json.loads(wire.readline(1 << 20))
                    require("error" not in msg, "RPC refused: "+method)
                    if method == "robot.subscribe":
                        if msg.get("method") == "robot.state":
                            return msg["params"]
                    elif msg.get("id") == 1:
                        return msg["result"]
            raise ValueError("no RPC reply")

    def state(self):
        return self.call("robot.subscribe", {"hz": 20})

    def sample(self):
        state = self.state()
        bus = self.call("robot.busStatus")
        health = self.call("robot.health")
        return bus, state, health, self.peer

    def set_yaw(self, yaw):
        result = self.call("robot.head", dict(neck_pitch=0., head_pitch=0.,
                                              head_yaw=yaw, head_roll=0.))
        require(isinstance(result, dict) and result.get("accepted") is True, "head not accepted")


def matches(s, yaw):
    head = s["head"]
    return (isinstance(head, list) and len(head) == 4 and
            all(type(x) in (int, float) and abs(x-y) <= EPS
                for x, y in zip(head, (0., 0., yaw, 0.))))


class Relay:
    """An observer cannot switch into a writer. A writer has one short window."""
    def __init__(self, robot, baseline=None):
        self.robot = robot
        self.window = BalanceWindow(baseline["errors"]) if baseline is not None else None
        self.baseline = baseline
        self.seq = 0
        self.slot = self.first_ready = self.last_poll = None
        self.last_write = None
        self.owned = 0.
        self.previous = 0.
        self.finished = False

    def poll(self):
        start = time.monotonic()
        b, s, h, run = self.robot.sample()
        now = time.monotonic()
        self.seq += 1
        self.slot = None
        require(b["build"] == BUILD, "wrong robotd build")
        ready = False
        if self.window:
            require(run == self.baseline["run"], "robotd changed")
            require(now-start < .10, "slow telemetry")
            require(matches(s, self.owned), "head intent conflict or missing readback")
            require(h["cpu_throttle"]["level"] == 0 and 0 < h["cpu_temp_c"] < 80,
                    "CPU temperature or throttling")
            ready = self.window.push(b, s, h, now, run_id=run)
            if ready:
                if self.first_ready is None:
                    self.first_ready = now
                self.slot = (self.seq, start)
            self.last_poll = now
        return dict(seq=self.seq, now=now, ready=ready, run=run, bus=b, state=s, health=h)

    def yaw(self, seq, yaw):
        now = time.monotonic()
        require(self.window and self.slot and seq == self.slot[0], "no fresh tracking slot")
        require(now-self.slot[1] < .10 and now-self.first_ready < 3., "expired tracking slot")
        self.slot = None
        require(type(yaw) in (int, float) and abs(yaw) <= LIMIT, "invalid yaw")
        require(abs(yaw-self.owned) <= math.radians(.65), "yaw jump")
        if self.last_write is not None:
            require(.12 <= now-self.last_write < .39, "image timing")
        self.last_write = now
        if yaw != self.owned:
            self.previous, self.owned = self.owned, yaw
            self.robot.set_yaw(yaw)
        return {"accepted_yaw": yaw, "seq": seq}

    def finish(self):
        if self.finished:
            return
        self.finished = True
        if self.owned == 0. and self.previous == 0.:
            return
        # After a lost response the daemon may still have either of our two
        # latest intents. Do not overwrite a different controller's head input.
        state = self.robot.state()
        if not matches(state, 0.):
            require(matches(state, self.owned) or matches(state, self.previous),
                    "head owner changed, not overwriting")
            self.robot.set_yaw(0.)
            time.sleep(.045)
            require(matches(self.robot.state(), 0.), "neutral intent not verified")
        self.owned = self.previous = 0.

    def deadline(self):
        if not self.window or self.last_poll is None:
            return 6.
        now = time.monotonic()
        limits = [self.last_poll+.18]
        if self.first_ready is not None:
            limits.append(self.first_ready+3.)
        if self.last_write is not None:
            limits.append(self.last_write+.39)
        return max(.0001, min(limits)-now)


def interrupted(*_):
    raise TimeoutError("SSH interrupted or watchdog expired")


def serve_peer(robot, baseline):
    relay = Relay(robot, baseline)
    for sig in (signal.SIGALRM, signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, interrupted)
    error = None
    try:
        while True:
            signal.setitimer(signal.ITIMER_REAL, relay.deadline())
            raw = sys.stdin.buffer.readline(512)
            if not raw:
                break
            msg = json.loads(raw)
            if msg == {"op": "close"}:
                break
            if msg == {"op": "poll"}:
                result = relay.poll()
            elif set(msg) == {"op", "seq", "yaw"} and msg["op"] == "yaw":
                result = relay.yaw(msg["seq"], msg["yaw"])
            else:
                raise ValueError("unsupported operation")
            print(json.dumps(result, allow_nan=False, separators=(",", ":")), flush=True)
    except Exception as exc:
        error = str(exc)[:190] or type(exc).__name__
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        try:
            relay.finish()
        except Exception as exc:
            error = "回中未确认，请现场接管 " + str(exc)[:120]
    try:
        print(json.dumps(dict(closed=True, error=error)), flush=True)
    except OSError:
        pass


def on_duck(baseline, expected_hostname):
    require(os.uname().nodename.split(".")[0] == expected_hostname, "wrong device")
    serve_peer(Daemon(), baseline)

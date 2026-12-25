"""Exercise the local control API against synthetic samples. No SSH or camera."""
import csv
import json
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mac_control import Handler
from tests.test_balance_window import telemetry
from tests.test_gaze import image
from tinyjepa.trial_control import Console


def sample():
    b, s, h = telemetry(1)
    h.update(cpu_temp_c=52, cpu_throttle={"level": 0})
    return dict(bus=b, state=s, health=h, seq=11, run="sim")


def fresh():
    now = time.time()
    return image(remote=False, selection=str(uuid4()), received=now, captured_ms=int(now*1000)-10)


class LocalLink:
    def __init__(self, baseline=None):
        self.closed = False
        self.baseline = baseline

    def request(self, op, timeout):
        assert op == "poll" and self.baseline is None
        return sample()

    def close(self):
        self.closed = True


class ConsoleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.server = srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        srv.hostport = "127.0.0.1:" + str(srv.server_port)
        self.console = srv.console = Console(srv, self.root, link_factory=LocalLink)
        srv.summary = fresh()
        self.headers = {"Origin": "http://" + srv.hostport, "Content-Type": "application/json",
                        "X-Microduck-Token": self.console.token}
        self.addCleanup(srv.server_close)
        self.addCleanup(self.console.shutdown)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, args=(.02,), daemon=True).start()

    def api(self, path, data=None, **extra):
        conn = HTTPConnection(self.server.hostport, timeout=3)
        try:
            if data is None:
                conn.request("GET", path, headers=extra)
            else:
                body = data if isinstance(data, bytes) else json.dumps(data)
                conn.request("POST", "/api/control/"+path, body, {**self.headers, **extra})
            response = conn.getresponse()
            raw = response.read()
            return response.status, (json.loads(raw) if "json" in response.getheader("Content-Type") else raw)
        finally:
            conn.close()

    def start(self, **extra):
        body = dict(confirmed=True, selection=self.server.summary["selection"], record_video=False)
        return self.api("start", {**body, **extra})

    def test_only_trusted_local_actions(self):
        self.assertEqual(self.api("/api/console")[1]["token"], self.console.token)
        for header in ({"Origin":"http://remote.invalid"}, {"Host":"localhost"},
                       {"Sec-Fetch-Site":"cross-site"}, {"X-Microduck-Token":"different"}):
            self.assertEqual(self.api("connect", {}, **header)[0], 403)
        self.assertEqual(self.api("yaw", {})[0], 404)
        self.assertEqual(self.api("connect", {"address": "other"})[0], 400)
        self.assertEqual(self.start(confirmed=1)[0], 400)
        self.assertEqual(self.start(record_video="yes")[0], 400)
        self.assertEqual(self.start(yaw=5)[0], 400)
        self.assertFalse(self.console.reader or self.console.trial)
        self.assertIn("一键跟随".encode(), self.api("/track")[1])
        self.assertIn(b"trialVideo", self.api("/trial-video.js")[1])

    def test_connect_and_stop_before_delayed_start(self):
        self.assertEqual(self.api("connect", {})[0], 200)
        for _ in range(50):
            if self.console.status()["connected"]:
                break
            time.sleep(.005)
        self.assertTrue(self.api("/api/console")[1]["ready"])
        self.api("stop", {})
        self.assertEqual(self.start()[0], 409)
        self.assertIsNone(self.console.trial)

    def test_bad_power_and_error_latch_block_without_writer(self):
        p = sample()
        next(j for j in p["bus"]["native"]["joints"] if j["id"] == 32)["volts"] = 6.4
        self.console.update(p)
        code, body = self.start()
        self.assertEqual(code, 409)
        self.assertIn("6.5", body["error"])
        self.assertEqual(self.summary()["outcome"], "blocked")
        self.server.summary = fresh()
        p = sample()
        p["bus"]["native"]["telemetry"]["failed_reads"] += 1
        self.console.update(p)
        self.assertTrue(self.console.status()["fault"])
        self.assertEqual(self.start()[0], 409)
        self.assertIsNone(self.console.trial)

    def test_no_target_switch_or_nonwalk(self):
        p = sample()
        p["state"]["policy"] = "home"
        self.console.update(p)
        self.assertEqual(self.start()[0], 409)
        self.assertIn("Walk",self.summary()["message"])
        self.console.update(sample())
        self.server.summary = fresh()
        self.assertEqual(self.start(selection=str(uuid4()))[0], 409)
        self.server.summary["received"] -= 1
        self.assertEqual(self.start()[0], 409)
        self.assertIsNone(self.console.trial)

    def summary(self):
        return json.loads((self.console.log.directory/"summary.json").read_text())

    def test_acknowledgements_and_one_click_stop(self):
        ready = threading.Event()

        def pending(link, baseline, selection, frame, show, cancelled, record):
            row = sample()
            show(row, True, 1, .25)
            record(row, frame(), active=True, count=1, peak=.25, sent_yaw=.004)
            ready.set()
            self.console.cancel.wait(2)
            if cancelled():
                raise ValueError("操作员结束跟随")

        self.console.update(sample())
        with patch("tinyjepa.trial_control.follow", pending):
            status, data = self.start()
            self.assertEqual(status, 200)
            self.assertTrue(data["running"])
            self.assertTrue(ready.wait(1))
            self.assertEqual(self.start()[0], 409)
            self.assertEqual(self.api("stop", {})[0], 200)
            self.console.trial.join(2)
        self.assertFalse(self.console.running)
        self.assertEqual(self.summary()["outcome"], "stopped")
        self.assertIn("归零",self.summary()["neutral"])
        self.assertEqual(self.summary()["replies"], 1)
        with (self.root/data["log"]/"samples.csv").open() as csvfile:
            self.assertEqual(len(list(csv.DictReader(csvfile))), 1)
        self.assertEqual(self.start()[0],409)

    def test_video_requires_opt_in_and_exact_current_directory(self):
        clip = bytes.fromhex("1a45dfa3")+b"synthetic"
        def upload(key, body=clip, kind="video/webm"):
            return self.api("video", body, **{"Content-Type":kind, "X-Microduck-Log":key})
        # No live telemetry, so the attempt logs the rejection without motion.
        key = self.start()[1]["log"]
        self.assertEqual(upload(key)[0], 409)
        self.server.summary = fresh()
        key = self.start(record_video=True)[1]["log"]
        self.assertEqual(upload("../"+key)[0], 409)
        self.assertEqual(upload(key, kind="audio/wav")[0], 415)
        self.assertEqual(upload(key)[1]["saved"], key+"/tracking.webm")
        self.assertEqual((self.root/key/"tracking.webm").read_bytes(), clip)
        self.assertEqual(upload(key)[0], 409)
        self.server.summary = fresh()
        key = self.start(record_video=True)[1]["log"]
        self.assertEqual(upload(key, b"\x00\x00\x00\x20ftypisom", "video/mp4")[0], 200)
        self.assertEqual(upload(key)[0], 409)
        self.assertIsNone(self.console.trial)

    def test_transport_close_failure_never_claims_neutral(self):
        self.console.update(sample())
        with patch("tinyjepa.trial_control.follow"), patch.object(LocalLink, "close", side_effect=TimeoutError()):
            self.start()
            self.console.trial.join(2)
        self.assertEqual(self.summary()["neutral"], "未确认")
        self.assertEqual(self.summary()["outcome"], "aborted")
        self.assertTrue(self.console.fault)


if __name__ == "__main__":
    unittest.main()

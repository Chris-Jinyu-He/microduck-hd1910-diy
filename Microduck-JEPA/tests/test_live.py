"""Exercise the live protocol over local pipes with synthetic pixels only."""
import base64
import math
import sys
import unittest
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from live import Worker, decode_request
from tests.test_tracking import frame


class LiveRequestTests(unittest.TestCase):
    def test_reset_and_binary_frame(self):
        self.assertEqual(decode_request("/api/reset", b""), {"reset": True})
        pixels = bytes(range(256)) * 64
        for source in ("demo", "camera"):
            request = decode_request(f"/api/frame?source={source}&ms=400&seq=2", pixels)
            self.assertEqual(base64.b64decode(request.pop("gray"), validate=True), pixels)
            self.assertEqual(request, {"source": source, "ms": 400, "seq": 2})

    def test_reject_invalid_frame(self):
        pixels = bytes(128 * 128)
        path = "/api/frame?source=demo&ms=0&seq=0"
        for url, body in [
            ("/api/reset", pixels), ("/api/other", pixels),
            (path, pixels[:-1]), (path, pixels + b"x"),
            (path + "&seq=1", pixels), (path.replace("demo", "invalid"), pixels),
            (path.replace("ms=0&", ""), pixels), (path.replace("ms=0", "ms=-1"), pixels),
            (path.replace("ms=0", f"ms={2**53}"), pixels),
            (path.replace("seq=0", f"seq={2**31}"), pixels),
            (path.replace("seq=0", "seq=1.5"), pixels),
        ]:
            with self.subTest(url=url, size=len(body)), self.assertRaises(ValueError):
                decode_request(url, body)


class LiveWorkerTests(unittest.TestCase):
    def test_numeric_error_is_a_score_and_string_error_is_a_failure(self):
        worker = Worker(local=True)
        self.addCleanup(worker.close)
        self.assertFalse(worker.remote)
        rows = []
        # At t=800 ms the first forecast matures. Change speed so its error
        # is nonzero and assert that the same process scores the next one.
        for seq, x in enumerate((10, 14, 18, 22, 30, 34)):
            path = f"/api/frame?source=demo&seq={seq}&ms={seq * 200}"
            rows.append(worker.exchange(decode_request(path, frame(x).tobytes())))
        self.assertEqual([row["n"] for row in rows], [0, 0, 0, 0, 1, 2])
        self.assertIsNone(rows[3]["error"])
        self.assertGreater(rows[4]["error"], 0)
        for i in (4, 5):
            self.assertEqual(rows[i]["past_pred"], rows[i - 2]["pred"])
            self.assertAlmostEqual(rows[i]["error"], math.dist(rows[i]["current"], rows[i - 2]["pred"]))
        self.assertAlmostEqual(rows[5]["mean"], (rows[4]["error"] + rows[5]["error"]) / 2)
        with self.assertRaises(RuntimeError):
            worker.exchange({"gray": "invalid!"})
        self.assertEqual(worker.exchange(decode_request("/api/reset", b"")), {"reset": True})


if __name__ == "__main__":
    unittest.main()

"""One stdio session per live lab. No camera device, network listener or file writes."""
import base64
import json
import sys

from . import benchmark
import numpy as np
from .tracking import Tracker


def send(record):
    print(json.dumps(record, ensure_ascii=False, allow_nan=False), flush=True)


def main():
    path = benchmark.MODELS / 'tiny_jepa.onnx'
    session, version = benchmark.open_model(path)
    tracker = Tracker(lambda x: benchmark.infer(session, x))
    send(dict(model=benchmark.digest(path), runtime=version, protocol=1))
    stream = sys.stdin.buffer
    source = None
    while True:
        line = stream.readline(23000)
        if not line:
            break
        if not line.endswith(b'\n'):
            raise ValueError("oversized or incomplete request")
        try:
            req = json.loads(line)
            if req == {"reset": True}:
                tracker.reset()
                source = None
                send({"reset": True})
                continue
            data = base64.b64decode(req["gray"], validate=True)
            if len(data) != 128*128 or req['source'] not in ('camera', 'demo'):
                raise ValueError("bad crop")
            if req['source'] != source:
                tracker.reset()
                source = req['source']
            frame = np.frombuffer(data, dtype=np.uint8).reshape(128, 128)
            send(tracker.push(frame, req["seq"], req["ms"]))
        except (KeyError, ValueError, TypeError):
            tracker.reset()
            send({"error": "输入帧无效，已清空预测历史"})


if __name__ == "__main__":
    main()

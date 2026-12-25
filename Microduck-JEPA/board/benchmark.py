"""CPU-only, open-loop replay for Tiny-JEPA. No camera, network or robot I/O."""
import argparse
import hashlib
import json
import math
import os
import platform
import resource
import sys
import time
import zipfile
from pathlib import Path

# Bound native thread pools in this process, including BLAS imported by NumPy.
for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
            "VECLIB_MAXIMUM_THREADS"):
    os.environ[key] = "1"

import numpy as np

MODELS = Path(__file__).resolve().parents[1] / "models"
MAX_SAMPLES = 1024
TOLERANCE = 1e-3


def load_samples(path):
    """Check the array headers before allocating memory on a small board."""
    headers = {(1, 0): np.lib.format.read_array_header_1_0,
               (2, 0): np.lib.format.read_array_header_2_0}
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        for key in ("frames", "pred", "truth"):
            name = key + ".npy"
            if name not in names and key != "frames":
                continue
            if names.count(name) != 1:
                raise ValueError("missing or duplicate array: " + key)
            info = archive.getinfo(name)
            with archive.open(info) as fp:
                read_header = headers.get(np.lib.format.read_magic(fp))
                if read_header is None:
                    raise ValueError("expected .npy v1 or v2")
                shape, _, dtype = read_header(fp)
                if key == "frames":
                    if len(shape) != 4 or not 1 <= shape[0] <= MAX_SAMPLES:
                        raise ValueError("expected 1 to 1024 three-frame samples")
                    n = shape[0]
                expected = (n, 3, 64, 64) if key == "frames" else (n, 2)
                if shape != expected or dtype != np.float32:
                    raise ValueError("{} must be float32 {}".format(key, expected))
                if info.file_size - fp.tell() != int(np.prod(expected)) * dtype.itemsize:
                    raise ValueError("incorrect byte count for " + key)
    with np.load(path, allow_pickle=False) as data:
        x = data["frames"]
        pred = data["pred"] if "pred" in data else None
        truth = data["truth"] if "truth" in data else None
    if not (x.min() >= 0 and x.max() <= 1):
        raise ValueError("frames require finite values in [0, 1]")
    if pred is not None and not np.isfinite(pred).all():
        raise ValueError("pred contains invalid values")
    if truth is not None and not (truth.min() >= 0 and truth.max() <= 64):
        raise ValueError("truth requires finite coordinates in [0, 64]")
    return x, pred, truth


def open_model(path):
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = opts.inter_op_num_threads = 1
    opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    opts.enable_cpu_mem_arena = False
    session = ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])
    inputs = session.get_inputs()
    outputs = {o.name: o for o in session.get_outputs()}
    if len(inputs) != 1 or inputs[0].name != "frames" or "xy" not in outputs:
        raise ValueError("expected input frames and output xy")
    for spec, dims in ((inputs[0], [3, 64, 64]), (outputs["xy"], [2])):
        if (spec.type != "tensor(float)" or not spec.shape or spec.shape[1:] != dims
                or isinstance(spec.shape[0], int) and spec.shape[0] != 1):
            raise ValueError("unexpected shape or dtype: " + spec.name)
    return session, ort.__version__


def infer(session, batch):
    xy = session.run(["xy"], {"frames": batch})[0]
    if xy.shape != (1, 2) or xy.dtype != np.float32 or not np.isfinite(xy).all():
        raise ValueError("expected a finite float32 xy[1,2]")
    return xy[0]


def validate(session, x, pred, truth):
    # Run exactly one forward pass per sample, independently of the timing loop.
    actual = np.stack([infer(session, x[i:i+1]) for i in range(len(x))])
    delta = float(np.max(np.abs(actual - pred))) if pred is not None else None
    err = np.linalg.norm(actual - truth, axis=1) if truth is not None else None
    return {
        "samples": len(x), "tolerance_px": TOLERANCE, "max_abs_delta_px": delta,
        "parity_ok": delta <= TOLERANCE if delta is not None else None,
        "mean_error_px": float(err.mean()) if err is not None else None,
        "p95_error_px": float(np.percentile(err, 95)) if err is not None else None,
    }


def measure(session, x, runs=100, hz=0, duration=None):
    """A paced run skips missed slots instead of issuing catch-up bursts."""
    interval = 1.0 / hz if hz else 0.0
    slots = math.ceil(duration * hz) if duration else runs
    start = time.perf_counter()
    end = start + (duration or slots * interval) if interval else None
    timings = []
    slot = 0
    while slot < slots:
        if interval:
            delay = start + slot * interval - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
        index = slot % len(x)
        batch = x[index:index+1]
        t0 = time.perf_counter()
        if end is not None and t0 >= end:
            break
        infer(session, batch)
        t1 = time.perf_counter()
        timings.append((t1 - t0) * 1000.0)
        slot += 1
        if interval and t1 > start + slot * interval:
            slot = math.ceil((t1 - start) * hz)
    if end is not None:
        time.sleep(max(0, end - time.perf_counter()))
    elapsed = time.perf_counter() - start
    if not timings:
        raise RuntimeError("no inference finished")
    p50, p95 = np.percentile(timings, [50, 95])
    return {
        "runs": len(timings), "target_hz": hz or None, "elapsed_s": elapsed,
        "missed_slots": slots - len(timings), "replay_hz": len(timings) / elapsed,
        "mean_ms": float(np.mean(timings)), "p50_ms": float(p50),
        "p95_ms": float(p95), "max_ms": max(timings),
        "inference_only_hz": 1000 / float(np.mean(timings)),
    }


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as fp:
        for block in iter(lambda: fp.read(131072), b""):
            h.update(block)
    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=MODELS / "tiny_jepa.onnx")
    parser.add_argument("--input", type=Path, default=MODELS / "sample.npz")
    parser.add_argument("--out", type=Path, help="new JSON file (never overwrite)")
    parser.add_argument("--hz", type=float, help="target rate, default unpaced, 5 with duration")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--runs", type=int, default=100, help="slots after validation")
    group.add_argument("--duration", type=float, help="seconds of paced replay, e.g. 600")
    args = parser.parse_args()
    if args.duration is not None and not 0.1 <= args.duration <= 3600:
        parser.error("--duration must be between 0.1 and 3600 seconds")
    if args.hz is not None and not 1 <= args.hz <= 60:
        parser.error("--hz must be between 1 and 60")
    if not 1 <= args.runs <= 100000:
        parser.error("--runs must be between 1 and 100000")
    if args.out and (args.out.exists() or not args.out.parent.is_dir()):
        parser.error("--out must be a new file in an existing directory")
    rate = args.hz or (5 if args.duration else 0)
    x, pred, truth = load_samples(args.input)
    session, version = open_model(args.model)
    check = validate(session, x, pred, truth)
    report = {
        "mode": "offline_replay", "machine": platform.machine(), "os": platform.system(),
        "provider": "CPUExecutionProvider", "threads": 1, "onnxruntime": version,
        "model_sha256": digest(args.model), "input_sha256": digest(args.input),
        "validation": check,
    }
    if check["parity_ok"] is not False:
        report["timing"] = measure(session, x, args.runs, rate, args.duration)
    else:
        report["error"] = "prediction mismatch, timing skipped"
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    report["peak_rss_mib"] = peak / (1024**2 if sys.platform == "darwin" else 1024)
    result = json.dumps(report, indent=2, allow_nan=False)
    if args.out:
        with args.out.open("x", encoding="utf8") as f:
            f.write(result + "\n")
    print(result)
    return 1 if "error" in report else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)

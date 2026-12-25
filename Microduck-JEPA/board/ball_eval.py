"""Deterministic synthetic tabletop evaluation. Run with python -B -m board.ball_eval.

Only the first click and RGB pixels reach BallDetector. Motion receives its
detections and simulated timestamps. The independent evaluator compares both
forecasts against the actual synthetic position two ticks after prediction.
"""
import argparse
import base64
import json
import math
import platform
from pathlib import Path
from time import perf_counter
import zlib

from . import benchmark
from .ball import BallDetector
from .ball_motion import Motion
import numpy as np

SEED = 490102
STEP_MS = 200
Y, X = np.mgrid[:128, :128].astype(np.float32) + .5
COLORS = [(231, 42, 28), (35, 178, 56), (38, 77, 236), (234, 174, 16)]


def _scenes():
    """Yield physical RGB coordinates, hidden-frame flags, and radius per clip."""
    # Ten straight traversals with no contact, in four principal directions
    # and diagonals. Every clip gets a fresh click on its first frame.
    t = np.arange(12)
    for k in range(10):
        x = 12 + 9.4*t
        y = 22 + 7.2*t if k >= 4 else np.full_like(t, 38 + 12*k)
        if k % 2:
            x = 128 - x
        if k in (3, 6, 7):
            x, y = y, x
        if k in (2, 5, 6, 9):
            y = 128 - y
        yield np.stack((x, y), axis=1), np.zeros(len(t), bool), 6+k%5

    for k, (dx, dy) in enumerate([(14.3, 8.1), (-11.9, 12.8), (16.5, -5.4),
                                  (7.5, -5.3), (-4.9, 8.8)]):
        # Integrate real wall contacts at the sphere radius, not the crop edge.
        n, radius = (40 if k < 3 else 36), (6, 8, 10, 9, 7)[k]
        p, v = np.array([25.7, 43.1]), np.array([dx, dy])
        xy = []
        for _ in range(n):
            xy.append(p.copy())
            p += v
            for axis in (0, 1):
                if p[axis] < radius or p[axis] > 128-radius:
                    wall = radius if p[axis] < radius else 128-radius
                    p[axis] = 2*wall - p[axis]
                    v[axis] *= -1
        hidden = np.zeros(n, bool)
        if k >= 3:
            hidden[[9, 24]] = True
        yield np.asarray(xy), hidden, radius

    # Long occlusion. Even after reappearing, the ball needs a fresh click
    # after the detector has retired its track. No click is provided here.
    t = np.arange(18)
    yield np.stack((22 + 4.3*t, 79 - 2*t), axis=1), (t >= 6) & (t < 12), 8
    yield np.tile([72.3, 46.7], (20, 1)), np.zeros(20, bool), 11


def _table(k):
    wood = 10*np.sin(.26*Y + np.sin(.07*X)) + .12*X
    rgb = wood[..., None] + np.array([115, 95, 85], dtype=np.float32)
    rgb[(X-95)**2 + (Y-94)**2 < 11**2] = COLORS[(k+1) % len(COLORS)]
    rgb[12:26, 41:74] = COLORS[(k+2) % len(COLORS)]
    return rgb


def _image(table, center, radius, color, hidden, step, rng):
    rgb = table.copy()
    if not hidden:
        x, y = center
        # Shade a small patch. The projected ball casts a soft shadow.
        x0, x1 = max(0, int(x-2*radius)), min(128, int(x+3*radius))
        y0, y1 = max(0, int(y-2*radius)), min(128, int(y+3*radius))
        roi = np.s_[y0:y1, x0:x1]
        dx, dy = (X[roi]-x)/radius, (Y[roi]-y)/radius
        shadow = np.exp(-((dx-.5)**2 + 1.7*(dy-.72)**2))
        patch = rgb[roi]
        patch *= (1-.44*shadow)[..., None]
        r2 = dx*dx + dy*dy
        mask = r2 <= 1
        light = .54 + .32*np.sqrt(1-r2[mask]) - .12*(dx[mask]+dy[mask])
        patch[mask] = light[:, None]*color
        patch[(dx+.34)**2+(dy+.34)**2 < .04] = (250, 250, 246)
    rgb *= .95 + .09*math.sin(step*.38)
    rgb += rng.standard_normal(rgb.shape, dtype=np.float32)*2.8
    return rgb.clip(0, 255).astype(np.uint8)


def _heading(delta):
    if np.linalg.norm(delta) < 1.2:
        return "静止"
    # Image coordinates: positive y points downwards.
    names = ["向右", "右下", "向下", "左下", "向左", "左上", "向上", "右上"]
    return names[round(math.atan2(delta[1], delta[0]) * 4 / math.pi) % 8]


def _group(points, hidden, retired):
    if hidden.any():
        return "occluded"
    if retired:
        return "after_loss"
    steps = np.diff(points, axis=0)
    if np.allclose(steps, 0):
        return "stationary"
    return "straight" if np.allclose(steps, steps[0]) else "bounce"


def _average(values):
    return float(np.mean(values)) if values else None


def _percentiles(values):
    return {name: float(np.percentile(values, q)) if values else None
            for name, q in (("p50_ms", 50), ("p95_ms", 95), ("max_ms", 100))}


def evaluate(predict, with_frames=False):
    """One protocol for the real ONNX engine and test predictors."""
    rng = np.random.default_rng(SEED)
    duration, inference, offsets = [], [], []
    visible = tp = hidden_count = hidden_hits = wrong = direction_n = correct = 0
    retired_frames = retired_hits = stale = reacquired = short_gaps = 0
    groups = ("all", "straight", "bounce", "stationary", "occluded", "after_loss")
    windows = dict.fromkeys(groups, 0)
    errors = {key: [] for key in groups}
    traces = []
    start = perf_counter()
    for k, (xy, hidden, radius) in enumerate(_scenes()):
        if hidden.any():
            kind = "long_loss" if hidden.sum() >= 5 else "occluded"
        else:
            kind = _group(xy, hidden, False)
        records = []
        traces.append(dict(kind=kind, frames=records))
        table, color = _table(k), COLORS[k % len(COLORS)]
        detector, motion = BallDetector(), Motion(predict)
        predictions = {}
        misses, retired = 0, False
        for i, center in enumerate(xy):
            rgb = _image(table, center, radius, color, hidden[i], i, rng)
            click = (int(center[0])+1, int(center[1])-1) if i == 0 else None
            begin = perf_counter()
            detection = detector.detect(rgb, click)
            result = motion.push(detection, i, STEP_MS*i)
            duration.append((perf_counter()-begin)*1000)
            if result["ms"] is not None:
                inference.append(result["ms"])
            record = dict(result, truth=(center/2).tolist(), visible=not hidden[i],
                          detection=detection, seq=i, time_ms=i*STEP_MS, click=click)
            if with_frames:
                record["rgb_z"] = base64.b64encode(zlib.compress(rgb.tobytes(), 1)).decode("ascii")
            records.append(record)

            # Only the evaluator sees future labels. Do not use the model's
            # cumulative online scores, which compare against noisy detections.
            if hidden[i]:
                misses += 1
                retired |= misses >= 5
                hidden_count += 1
                hidden_hits += int(detection is not None)
            elif retired:
                retired_frames += 1
                retired_hits += int(detection is not None)
            else:
                visible += 1
                if misses:
                    short_gaps += 1
                if detection is not None:
                    offset = math.dist((detection["x"], detection["y"]), center)/2
                    if offset <= 2:
                        tp += 1
                        offsets.append(offset)
                        reacquired += int(misses > 0)
                    else:
                        wrong += 1
                if i and not misses:
                    direction_n += 1
                    correct += int(result["direction"] == _heading(center-xy[i-1]))
                misses = 0

            if result["pred"] is not None and result["linear"] is not None:
                predictions[i+2] = result["pred"], result["linear"]
            if i < 4:
                continue
            group = _group(xy[i-4:i+1], hidden[i-4:i+1], retired)
            record["group"] = group
            for key in ("all", group):
                windows[key] += 1
            pair = predictions.pop(i, None)
            if group in ("occluded", "after_loss"):
                blocked = retired or hidden[i-2:i+1].any()
                stale += int(result["past_pred"] is not None or (result["pred"] is not None and blocked))
            elif pair is not None and result["past_pred"] is not None:
                # Require a valid track through maturity, and score the exact
                # predictions saved two steps ago, never the newest prediction.
                target = center / 2
                distances = tuple(math.dist(target, p) for p in pair)
                record["truth_error_px"], record["truth_linear_error_px"] = distances
                for key in ("all", group):
                    errors[key].append(distances)

    scores = {key: dict(windows=windows[key], n=len(rows),
                        mean_error_px=_average([a for a, _ in rows]),
                        linear_mean_error_px=_average([b for _, b in rows]))
              for key, rows in errors.items()}
    return dict(mode="synthetic_rgb_tabletop", seed=SEED, frames=len(duration), clips=k+1,
                step_ms=STEP_MS, horizon_ms=2*STEP_MS, grid_size=64,
                detection=dict(eligible_visible_frames=visible, true_positives=tp,
                               hit_rate=tp/visible, tolerance_px=2, wrong_target=wrong,
                               mean_center_error_px=_average(offsets), hidden_frames=hidden_count,
                               hidden_false_positives=hidden_hits, short_gaps=short_gaps,
                               immediate_reacquisitions=reacquired,
                               locked_out_visible_frames=retired_frames,
                               locked_out_detections=retired_hits, stale_predictions=stale),
                direction=dict(correct=correct, n=direction_n, accuracy=correct/direction_n),
                scores=scores, timing=dict(elapsed_s=perf_counter()-start,
                    processing=_percentiles(duration), inference=_percentiles(inference),
                    processing_over_200ms=sum(t>STEP_MS for t in duration),
                    note="模拟时间，无等待。处理耗时含检测、预测和在线计分，不含绘制、传输和独立评估。"),
                traces=traces)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-frames", action="store_true",
                        help="Include base64-encoded zlib RGB frames for replay")
    args = parser.parse_args()
    model = benchmark.MODELS / "tiny_jepa.onnx"
    session, version = benchmark.open_model(model)
    hardware = Path("/proc/device-tree/model")
    report = evaluate(lambda x: benchmark.infer(session, x), with_frames=args.with_frames)
    report.update(model_sha256=benchmark.digest(model), machine=platform.machine(),
                  hardware=hardware.read_text().strip("\x00\n") if hardware.is_file() else platform.machine(),
                  os=platform.system(), python=platform.python_version(), numpy=np.__version__,
                  onnxruntime=version, provider="CPUExecutionProvider", threads=1)
    print(json.dumps(report, ensure_ascii=False, allow_nan=False, separators=(",", ":")))


if __name__ == "__main__":
    main()

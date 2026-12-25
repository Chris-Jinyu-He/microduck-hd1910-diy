"""Experiment 03. Offline synthetic optical feedback with the existing ONNX model."""
from base64 import b64encode
from uuid import uuid4

from board import benchmark
from board.ball_worker import BallSession
from tinyjepa.gaze import Preview
from track import BallHandler, RGBFrame
import numpy as np

Y, X = np.mgrid[:128, :128] + .5
ORIGIN = 1798206000000  # deterministic simulation clock, never a live observation


def scene(cx, cy, visible):
    rgb = np.full((128, 128, 3), (29, 38, 44), dtype=np.uint8)
    if visible:
        rgb[(X-cx)**2 + (Y-cy)**2 <= 9**2] = (248, 244, 244)
    return rgb.tobytes()


def simulate(model, dx, *, hide=None, edge=False, gain=2.5, collect=None):
    """Synthetic pinhole approximation, one-frame delay. gain is illustrative."""
    session = BallSession(lambda batch: benchmark.infer(model, batch))
    display = Preview()
    selection = str(uuid4())
    previous, rows, yaw = {}, [], 0.
    for i in range(19):
        cx, cy = 64 + dx + gain*yaw, (16 if edge else 64)
        req = RGBFrame(source="demo", seq=i, ms=i*200, rotation=270, zoom=100, left=0, top=0,
                       rgb=b64encode(scene(cx, cy, i != hide)).decode())
        req.selection, req.captured_ms = selection, ORIGIN+i*200
        if not i:
            req["seed"] = [int(cx), int(cy)]
        now = req.captured_ms/1000+.02
        row = session.request(req)
        BallHandler.annotate(req, row, previous, now)
        row.update(source="demo", remote=False, seq=i, received=now)
        if collect is not None:
            collect.append(dict(row))
        status, yaw = display.update(row, now)
        previous = row
        rows.append(dict(t=i*.2, dx=row["frame_xy"][0]-64 if row["frame_xy"] else None,
                         forecast=2*row["pred"][0]-64 if row["pred"] else None,
                         yaw=yaw, state=status))
    return rows


def fmt(x):
    return "     —" if x is None else f"{x:+6.2f}"


def main():
    model, version = benchmark.open_model(benchmark.MODELS / "tiny_jepa.onnx")
    print(f"离线模拟 · Tiny-JEPA ONNX Runtime {version} · 无网络、相机或舵机连接")
    print("合成白圆，模拟每度偏航使图像横移 2.5 像素，延迟 1 帧。正角向左，负角向右。")
    for title, dx, opts in (("右侧", 9, {}), ("左侧", -9, {}), ("居中", 0, {}),
                            ("遮挡", 13, {"hide": 8}), ("靠边", 13, {"edge": True})):
        rows = simulate(model, dx, **opts)
        print(f"\n{title} · 最大偏航量 {max(abs(r['yaw']) for r in rows):.2f}°")
        print("  秒    实测Δx   预测Δx    偏航°   状态")
        for r in rows:
            print(f"{r['t']:4.1f}    {fmt(r['dx'])}   {fmt(r['forecast'])}   "
                  f"{r['yaw']:+6.2f}   {r['state']}")
            if r["state"].startswith(("已停止", "白圆太靠边")):
                break
    print("\n完成。角度为数值预览，模拟比例未经实机标定。")


if __name__ == "__main__":
    main()

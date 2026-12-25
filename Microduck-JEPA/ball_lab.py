"""Run the colour-ball challenge and build a portable, offline replay."""
import argparse
import base64
from datetime import datetime
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import webbrowser
import zlib

from tinyjepa.connection import connection

ROOT = Path(__file__).resolve().parent
FILES = ("board/ball.py", "board/ball_motion.py", "board/ball_eval.py",
         "board/benchmark.py", "models/tiny_jepa.onnx")


def digest(rel):
    return hashlib.sha256((ROOT / rel).read_bytes()).hexdigest()


def run(local=False):
    if local:
        command = [sys.executable, "-B", "-m", "board.ball_eval", "--with-frames"]
    else:
        cfg = connection()
        print("连接已配置的机器鸭。若需要 SSH 密码，请只在当前终端输入。", flush=True)
        checks = " ".join("'{}  {}'".format(digest(name), name) for name in FILES)
        remote = ('set -eu; '
                  'cd "$HOME/Microduck-JEPA"; '
                  "printf '%s\\n' " + checks + " | sha256sum --check --quiet - >&2; "
                  "exec nice -n 15 .venv/bin/python -B -m board.ball_eval --with-frames")
        command = cfg.remote(remote)
    raw = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE,
                         check=True, timeout=180).stdout
    data = json.loads(raw)
    if data["model_sha256"] != digest("models/tiny_jepa.onnx"):
        raise ValueError("实验与本机的 ONNX 版本不一致")
    if not local and data["machine"] not in ("aarch64", "arm64"):
        raise ValueError("主板架构不符合预期")
    data["backend"] = "local" if local else "board"
    data["created"] = datetime.now().astimezone().isoformat(timespec="seconds")
    data["source_sha256"] = {name: digest(name) for name in FILES if name.endswith(".py")}
    return data


def image_uri(encoded):
    """Lossless PNG from the exact synthetic input, no image library required."""
    raw = zlib.decompressobj()
    rgb = raw.decompress(base64.b64decode(encoded, validate=True), 49153)
    if len(rgb) != 49152 or not raw.eof or raw.unused_data:
        raise ValueError("合成图像编码不符合 128 × 128 RGB 约定")
    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind+payload))
    header = struct.pack(">IIBBBBB", 128, 128, 8, 2, 0, 0, 0)
    rows = b"".join(b"\x00" + rgb[i:i+384] for i in range(0, len(rgb), 384))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
           + chunk(b"IDAT", zlib.compress(rows, 2)) + chunk(b"IEND", b""))
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def save(data, folder):
    pictures = []
    for trace in data["traces"]:
        pictures.append([image_uri(row.pop("rgb_z")) for row in trace["frames"]])
    if sum(map(len, pictures)) != data["frames"]:
        raise ValueError("回放帧数不一致")
    web = ROOT / "web"
    page = (web/"ball.html").read_text(encoding="utf-8")
    for key, value in (("STYLE", (web/"ball.css").read_text(encoding="utf-8")),
                       ("LOGIC", (web/"ball.js").read_text(encoding="utf-8")),
                       ("RESULTS", json.dumps(data, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")),
                       ("FRAMES", json.dumps(pictures))):
        token = "/*__" + key + "__*/"
        if page.count(token) != 1:
            raise ValueError("回放模板缺少 " + key)
        page = page.replace(token, value)
    folder.mkdir(parents=True, exist_ok=True)
    name = folder / ("ball-" + data["backend"] + "-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    with name.with_suffix(".json").open("x",encoding="utf-8") as f:
        json.dump(data, f, allow_nan=False, ensure_ascii=False, indent=2)
        f.write("\n")
    path = name.with_suffix(".html")
    with path.open("x",encoding="utf-8") as f:
        f.write(page)
    return path


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--local", action="store_true", help="用 Mac 复跑，不连接机器鸭")
    p.add_argument("--no-browser", action="store_true", help="仅保存结果和离线回放")
    args = p.parse_args()
    print("实验 02 · 合成 RGB 画面，不访问相机或舵机。", flush=True)
    data = run(args.local)
    path = save(data, ROOT/"results"/"ball")
    print(data["backend"], data["frames"], "帧", data["scores"]["all"], flush=True)
    print("离线回放", path, "\n逐帧数据", path.with_suffix(".json"), flush=True)
    if not args.no_browser:
        webbrowser.open(path.as_uri())


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("已取消。")
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, zlib.error) as e:
        msg = "SSH 或评测进程未完成，请检查上方提示和板端文件版本。" if isinstance(e, subprocess.SubprocessError) else str(e)
        sys.exit("实验停止 · " + msg)

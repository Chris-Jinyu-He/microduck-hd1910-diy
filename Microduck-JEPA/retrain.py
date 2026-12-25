"""One-click full rerun. Keep the previous model and its results together."""
import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def package_board():
    """Ship only the tested runtime inputs, never the Mac environment."""
    replay = json.loads((ROOT / "results/mac-replay.json").read_text())
    if not replay["validation"]["parity_ok"]:
        raise ValueError("离线复测未通过")
    for filename, key in (("tiny_jepa.onnx", "model_sha256"), ("sample.npz", "input_sha256")):
        if hashlib.sha256((ROOT / "models" / filename).read_bytes()).hexdigest() != replay[key]:
            raise ValueError("文件已变化，请先重新复测 " + filename)
    target = ROOT / "dist/Microduck-JEPA-board.zip"
    target.parent.mkdir(exist_ok=True)
    tmp = target.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for name in ("board/benchmark.py", "board/README.md", "board/LIVE.md",
                     "board/worker.py", "board/ball_worker.py", "board/tracking.py", "board/__init__.py",
                     "board/ball.py", "board/ball_motion.py", "board/ball_eval.py", "board/BALL.md",
                     "board/arm64-py313.lock", "models/tiny_jepa.onnx", "models/sample.npz"):
            bundle.write(ROOT / name, "Microduck-JEPA/" + name)
    tmp.replace(target)
    print("已生成主板复测和实时推理包", target)


def main():
    backup=ROOT/'runs'/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    for name in ('models','results'):
        if (ROOT/name).is_dir():
            shutil.copytree(ROOT/name,backup/name)
    print('已备份原模型和指标到',backup,flush=True)
    for program in ('train.py','export_eval.py'):
        subprocess.run([sys.executable,'-B','-u',str(ROOT/program)],check=True,cwd=ROOT)
    replay=ROOT/'results'/'mac-replay.json'
    if replay.exists():
        replay.rename(backup/'previous-replay.json')
    subprocess.run([sys.executable,'-B','board/benchmark.py','--out',str(replay)],check=True,cwd=ROOT)
    package_board()
    print('已生成新模型与报告。运行 01 查看，原模型仍保存在',backup)


if __name__=='__main__':
    main()

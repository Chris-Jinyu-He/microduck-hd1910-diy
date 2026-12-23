"""Rebuild the five unsliced Microduck plates from the pinned 3MF. No device access."""

import argparse
import csv
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

import numpy as np
import trimesh as tm

ROOT = Path(__file__).resolve().parents[1]
GEOMETRY = ROOT / "tools" / "geometry"
REV = "da5d495329a463b4399998c994592c418dfb2bbf"
UPSTREAM = "打印/microduck-飞特版- 机械行者 拓竹摆盘BambuStudio2026-12-16修改.3mf"
URL = (
    f"https://raw.githubusercontent.com/fanhao375/microduck-replica-cad/{REV}/"
    + quote(UPSTREAM)
)
SHA256 = "e3f7afb661cacb019a19003252800fcdefe6cc64c8de78a7ab53f253ff300226"
SIZE = 5162431
COUNTS = {"00P": 1, "01P": 10, "02P": 8, "03P": 6, "04": 4}


def read_input(source):
    with source.open("rb") if source else urlopen(URL, timeout=90) as stream:
        raw = stream.read(SIZE + 1)
    if len(raw) != SIZE or hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError(
            "3MF 大小或 SHA-256 不符。请核对原始版本，勿用切片后另存的工程。"
        )
    return raw


def manifest():
    with (ROOT / "data/parts.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    layouts = json.loads((ROOT / "data/layout.json").read_text(encoding="utf-8"))
    if (
        len({row["文件"] for row in rows}) != 39
        or len(rows) != 39
        or set(layouts) != set(COUNTS)
    ):
        raise ValueError("零件清单或分盘清单不完整")
    for plate, n in COUNTS.items():
        names = {r["文件"] for r in rows if r["盘号"] == plate}
        if len(names) != n or names != set(layouts[plate]):
            raise ValueError(f"{plate} 摆盘与零件清单不符")
    return rows, layouts


def check_mesh(mesh, row):
    dims = [float(row[f"{axis}_mm"]) for axis in "XYZ"]
    if not (
        mesh.is_volume
        and mesh.body_count == 1
        and np.allclose(mesh.extents, dims, atol=0.02, rtol=0)
        and abs(mesh.volume - float(row["体积_mm3"])) < 0.1
    ):
        raise ValueError(
            f"{row['文件']} 实体、尺寸或体积偏离打印记录，请核对输入和依赖。"
        )


def pack(ready, dest):
    rows, layouts = manifest()
    if {f.name for f in ready.glob("*.stl")} != {r["文件"] for r in rows}:
        raise ValueError("重建结果与 39 个模型的清单不一致")
    dest.mkdir()
    scenes = {plate: tm.Scene() for plate in COUNTS}
    for row in rows:
        plate, name = row["盘号"], row["文件"]
        original = ready / name
        mesh = tm.load_mesh(original)
        check_mesh(mesh, row)
        group = "parts" if plate in scenes else "options"
        folder = dest / group / plate
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(original, folder / name)
        if plate not in scenes:
            continue
        x, y, angle = layouts[plate][name]
        mesh.apply_transform(
            tm.transformations.rotation_matrix(np.deg2rad(angle), [0, 0, 1])
        )
        mesh.apply_translation([x, y, -mesh.bounds[0, 2]])
        if np.min(mesh.bounds[0]) < -0.001 or np.max(mesh.bounds[1]) > 256:
            raise ValueError(f"{plate}/{name} 超出 256 mm 构建范围")
        mesh.units = "mm"
        scenes[plate].add_geometry(mesh, geom_name=name, node_name=name)
    (dest / "plates").mkdir()
    for plate, scene in scenes.items():
        path = dest / "plates" / f"{plate}.3mf"
        scene.export(path)
        loaded = tm.load_scene(path)
        if set(loaded.geometry) != set(layouts[plate]) or not np.allclose(
            loaded.bounds, scene.bounds, atol=0.001
        ):
            raise ValueError(f"{plate} 回读的零件名称或摆放范围不符")
        for key, m in scene.geometry.items():
            exported = loaded.geometry[key]
            if (
                not np.allclose(exported.bounds, m.bounds, atol=0.001)
                or not exported.is_volume
            ):
                raise ValueError(f"{plate}/{key} 回读失败")
        print(f"{plate}  {len(scene.geometry):2} 件，3MF 回读通过")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--source", type=Path, help="未改动的上游 3MF 文件，可离线使用")
    inputs.add_argument(
        "--download", action="store_true", help="从固定的 GitHub 版本下载 3MF"
    )
    parser.add_argument(
        "--out", type=Path, default=ROOT / "build" / "print", help="新的输出目录"
    )
    args = parser.parse_args()
    target = args.out.resolve()
    if target.exists():
        parser.error(
            "输出目录已存在。保留旧结果，请用 --out build/print-v2 指定新目录。"
        )
    try:
        data = read_input(args.source)
        target.parent.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as workspace:
            wd = Path(workspace)
            (wd / "src").mkdir()
            (wd / "src" / "FT.3mf").write_bytes(data)
            shutil.copyfile(GEOMETRY / "frames.json", wd / "frames.json")
            task = subprocess.run(
                [sys.executable, "-E", str(GEOMETRY / "build.py")],
                cwd=wd,
                check=False,
                stdout=subprocess.PIPE,
            )
            if task.returncode:
                raise ValueError("几何生成失败，未发布本次构建。")
            pack(wd / "ready", wd / "result")
            (wd / "result").rename(target)
    except (ValueError, OSError) as error:
        parser.exit(1, f"构建停止，{error}\n")
    print(f"生成 5 个未切片的摆盘和 39 个 STL。输出目录 {target}")


if __name__ == "__main__":
    main()

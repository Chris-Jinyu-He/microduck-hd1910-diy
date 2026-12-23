"""Microduck HD-1910. Use tools/rebuild.py. All dimensions in mm.
Offset cutters are defined in the individual hardware frames from frames.json, then
transformed into each printable part, without scaling its external geometry.
"""

import json
from pathlib import Path

import manifold3d as md
import numpy as np
import trimesh as tm
from orient import flatfiles

M = md.Manifold
ROOT = Path("ready")
LENS_D = 17.50
LENS_DEPTH = 7.00
CAMERA_FACE = -7.45
PIN_D = 3.40
PLAY = 0.12


def solid(m):
    return M(md.Mesh64(np.array(m.vertices), np.array(m.faces, dtype=np.uint64)))


def box(lo, hi):
    return M.cube(np.subtract(hi, lo)).translate(lo)


def cyl(x, y, z0, z1, d):
    return M.cylinder(z1 - z0, d / 2, quality=128).translate([x, y, z0])


def totri(s):
    a = s.to_mesh64()
    return tm.Trimesh(a.vert_properties[:, :3], a.tri_verts, process=False)


def adapt():
    ROOT.mkdir(exist_ok=True)
    frames = json.loads(Path("frames.json").read_text())
    flat = flatfiles({"30a": 0, "30b": 0, "43": 0})
    stats = {}
    for key in json.loads(Path("positions.json").read_text()):
        m = tm.load(flat.get(key, "mesh/" + key + ".stl"))
        assert m.is_volume
        s = solid(m)
        before = m.volume

        def trim(i, tool, part=key):
            nonlocal s
            r = np.linalg.inv(frames["plastic"][part]) @ np.array(
                frames["hardware"][str(i)]
            )
            s -= tool.transform(r[:3, :4])

        if key == "2":
            # Front counterbore only. The shoulder and three locking lugs stay at the rear.
            ax = m.bounds.mean(0)
            s -= cyl(ax[0], ax[1], -1, LENS_DEPTH, LENS_D)
        elif key == "10":
            # 21 x 13.5 board standoff pattern. Retain the original screw bores.
            for x in (-10.50, 10.50):
                for z in (-6.75, 6.75):
                    trim(
                        49,
                        box(
                            [x - 2.45, -10, z - 2.45], [x + 2.45, CAMERA_FACE, z + 2.45]
                        ),
                    )
        elif key in ["4", "12"]:
            # Two servo cavities in opposing halves. Do not cut the Ø16 drive features.
            for i in [45, 46]:
                trim(
                    i,
                    box(
                        [-17 - PLAY, -10 - PLAY, -11.5 - PLAY],
                        [17 + PLAY, 10 + PLAY, 11.2 + PLAY],
                    ),
                )
        elif key == "39":
            # POGO contact tails and the right battery guide. Preserve the central lock.
            for x in (-16.83, 16.97):
                trim(1, cyl(x, 0.645, 0.95, 3.45, PIN_D))
            # Keep both integral retention lips at y=-7.91...-6.41.
            for y1, y2, z1, z2 in [
                (-10.38, -8.05, -13.50, 30.5),
                (-6.20, -4.00, -13.50, 30.5),
                (-8.06, -6.19, -6.34, 23.38),
            ]:
                trim(8, box([18.65, y1, z1], [19.45, y2, z2]))
        elif key in ["41", "52"]:
            if key == "41":
                # Fuse a separate coincident boss by embedding its foot into the wall by 0.025 mm.
                a, b = sorted(m.split(), key=lambda m: -m.volume)
                s = solid(a) + solid(b).translate([0, 0, -0.025])
            trim(8, box([-19.42, 1.50, -35.50], [19.42, 10.32, -34.55]))
            trim(
                5 if key == "41" else 4,
                box([-17.12, -10.12, -11.62], [-10.7, 10.12, -10.9]),
            )
        if key in ("2", "4", "10", "12", "39", "41", "52"):
            s = s.simplify(0.0001)
            n = totri(s)
            assert n.is_volume
        else:
            n = m
        f = ROOT / (key + ".stl")
        n.export(f)
        a = tm.load(f)
        stats[key] = {
            "volume": round(float(a.volume), 5),
            "removed": round(float(before - a.volume), 5),
            "xyz": np.round(a.extents, 3).tolist(),
            "faces": len(a.faces),
            "closed": bool(a.is_volume),
            "bodies": len(a.split(only_watertight=False)),
        }
        if (
            not a.is_volume
            or stats[key]["bodies"] != 1
            or abs(a.volume - before) > 0.01
        ):
            print(key, stats[key])
    Path("geometry.json").write_text(json.dumps(stats, indent=1))


if __name__ == "__main__":
    adapt()

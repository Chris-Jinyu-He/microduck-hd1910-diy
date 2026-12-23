"""HD1910 Microduck passive supine alignment fixture. All dimensions in mm.
X points to the duck's left, Y towards head, Z out of the print bed.
No clamps. Primary references: paired sole planes, heel, shank, thigh,
back shell cradles. Head rests in an open relief with no chin contact.
"""

from pathlib import Path

import manifold3d as md
import numpy as np
import trimesh as tm
from shapely.geometry import box
from shapely.geometry.polygon import orient

out = Path(__file__).resolve().parents[1] / "build" / "jig"


def poly(coords, h):
    verts = np.asarray(coords, dtype=float)
    x, y = verts.T
    if (x @ np.roll(y, -1) - y @ np.roll(x, -1)) < 0:
        verts = verts[::-1]
    return md.CrossSection([verts.copy()]).extrude(h)


def rect(a, b, c, d, h, r=0):
    if r:
        v = box(a + r, b + r, c - r, d - r).buffer(r, quad_segs=6)
        return poly(list(orient(v, sign=1).exterior.coords)[:-1], h)
    return md.Manifold.cube((c - a, d - b, h)).translate((a, b, 0))


def xz(points, y0, y1):
    return poly(points, y1 - y0).rotate((90, 0, 0)).translate((0, y1, 0))


def yz(points, x0, x1):
    return poly(points, x1 - x0).rotate((90, 0, 90)).translate((x0, 0, 0))


def union(parts):
    return md.Manifold.batch_boolean(parts, md.OpType.Add)


# Positions give a common 0.5 mm nominal vertical settling allowance at each reference.
def design():
    parts = []
    add = parts.append
    # Foot fence, two tall faces per foot leave inspection window on the sole.
    add(rect(0, -5.6, 75.1, 16.5, 3.8, 2.6))
    add(
        xz(
            [
                (22.8, 0),
                (74.8, 0),
                (74.8, 51.8),
                (71.6, 55),
                (60.2, 55),
                (57, 51.8),
                (57, 16),
                (54, 13),
                (43.6, 13),
                (40.6, 16),
                (40.6, 51.8),
                (37.4, 55),
                (26, 55),
                (22.8, 51.8),
            ],
            -4.7,
            -0.35,
        )
    )
    for u in (22.8, 71.2):
        add(yz([(-4.7, 0), (17, 0), (17, 5), (0.1, 49.6), (-4.7, 49.6)], u, u + 3.6))
    add(rect(32.3, 0.5, 65.3, 15.5, 6.1, 2.0))
    # Sole reference centre witness.
    add(rect(48.2, -5.0, 49.4, -0.6, 14.8, 0.4))
    # The long side rails support shank and thigh without covering the toe or knee.
    add(rect(41.2, 9, 56.4, 93.5, 4.2, 2.4))
    add(rect(47, 11, 50.6, 91, 6.1, 1.2))
    add(rect(39.2, 36, 58.4, 45.0, 15.6, 1.9))
    add(rect(42.7, 73.7, 61.3, 87, 12.5, 2.1))
    add(rect(37.5, 66.0, 75.8, 87.5, 4.2, 3.1))
    add(rect(71.9, 66.5, 75.8, 86.5, 28.4, 1.5))
    add(rect(56, 75, 73.6, 79.4, 7.2, 1.3))
    # Tie the two rails without placing a bar behind the battery, switch or cables.
    add(rect(20.9, 80.5, 56.4, 95.2, 4.2, 3.1))
    add(poly([(20.9, 94), (20.9, 85), (40, 66), (50, 66), (50, 75), (31, 94)], 4.2))
    add(rect(20.9, 85, 33.7, 230.6, 4.2, 2.5))
    add(rect(25.5, 87.5, 29.1, 224, 7.2, 1.4))
    add(rect(21, 112, 37.5, 137.5, 4.2, 2.4))
    add(rect(21.1, 118, 28.2, 135, 11.4, 1.9))
    add(rect(33.65, 115, 37.5, 134, 30.4, 1.55))
    # Concave back of head, a midline slot leaves room for wires.
    add(
        xz(
            [
                (5.5, 0),
                (36.8, 0),
                (36.8, 42.4),
                (35, 42.4),
                (33, 38.6),
                (30, 34.6),
                (27, 31.9),
                (24, 30.1),
                (21, 28.8),
                (18, 27.8),
                (15, 26.9),
                (12, 26.3),
                (9, 25.9),
                (5.5, 25.6),
            ],
            211,
            229.6,
        )
    )
    side = union(parts)
    return union(
        [
            side,
            side.mirror((1, 0, 0)),
            rect(-8, -5.6, 8, 16.5, 3.8),
            rect(-31, 150.5, 31, 161.5, 4.2, 2.6),
            rect(-27, 153.5, 27, 157.3, 6.8, 1.4),
            rect(-36.8, 208.5, 36.8, 231.4, 4.2, 2.3),
        ]
    )


def mesh(jig):
    s = jig.to_mesh64()
    return tm.Trimesh(vertices=s.vert_properties[:, :3], faces=s.tri_verts)


if __name__ == "__main__":
    out.mkdir(exist_ok=True, parents=True)
    jig = design()
    piece = mesh(jig)
    print(
        "solid",
        jig.status(),
        piece.is_volume,
        "parts",
        piece.body_count,
        "mm",
        piece.extents,
        "volume cm3",
        piece.volume / 1000,
        "faces",
        len(piece.faces),
    )
    assert piece.is_volume and piece.body_count == 1 and piece.bounds[0, 2] == 0
    piece.export(out / "HD1910_ZERO.stl")
    m = tm.load(out / "HD1910_ZERO.stl")
    print("STL", m.is_volume, m.body_count)
    assert m.is_volume and m.body_count == 1

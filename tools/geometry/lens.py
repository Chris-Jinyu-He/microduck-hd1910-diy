"""Optional pair for a non-removable IMX219 barrel. Keep the original azimuth pattern."""

from pathlib import Path

import trimesh as tm
from adapt import M, cyl, solid, totri


def camera():
    out = []
    for key, center in [("2", (15.000003, 15.000003)), ("10", (43.82535, 23.82649))]:
        n = tm.load(("mesh/" if key == "2" else "ready/") + key + ".stl")
        x, y = center
        s = solid(n) - cyl(x, y, -1, 14, 17.5)
        if key == "10":
            # Expand each keyway by ~0.15 mm radially and tangentially.
            for a in (30, 150, 270):
                notch = cyl(0, 0, -0.1, 1.6, 19.40) ^ M.cube([11, 3.75, 2]).translate(
                    [0, -1.875, -0.2]
                )
                s -= notch.rotate([0, 0, a]).translate([x, y, 0])
        file = Path("ready") / (key + "_wide.stl")
        totri(s.simplify(0.0001)).export(file)
        m = tm.load(file)
        out.append(s.translate([-x, -y, 0]))
        print(key, m.is_volume, len(m.split()), m.volume)
        assert m.is_volume and len(m.split(only_watertight=False)) == 1
    ring = out[0].rotate([0, 0, -15]).translate([0, 0, -8])
    panel = out[1]
    assert abs((ring ^ panel).volume()) < 0.001
    test = cyl(0, 0, -12, 17, 16.94)
    print("Lens clearance", test.min_gap(panel, 0.5), test.min_gap(ring, 0.5))
    assert test.min_gap(panel, 0.5) > 0.26 and test.min_gap(ring, 0.5) > 0.26


if __name__ == "__main__":
    camera()

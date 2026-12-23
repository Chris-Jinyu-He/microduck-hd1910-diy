"""Optional pair for the reference 5.0 x 2.5 mm rear pilot. Verify the screw stack before use."""

import trimesh as tm
from adapt import cyl, solid, totri


def variant():
    for k, ys in [("27a", (12.192, 34.192)), ("27b", (35.467, 13.467))]:
        src = tm.load("ready/" + k + ".stl")
        m = solid(src)
        for x, y in zip([13.022, 48.799], ys):
            m += cyl(x, y, 0, 1.16, 6.4)
            m -= cyl(x, y, 1.16, 4.0, 5.65)
            m -= cyl(x, y, -1, 1.2, 2.64)
        # Reduce the four locating spigots above the mounting lands, preserving full base diameter.
        for x, y in (
            (5.022, 34.692),
            (21.022, 34.692),
            (26.299, 26.192),
            (26.299, 42.192),
        ):
            if k == "27b":
                y = 47.659 - y
            m -= cyl(x, y, 4.0, 6.2, 2.35) - cyl(x, y, 3.9, 6.3, 1.34)
        f = "ready/" + k + "_pin.stl"
        totri(m.simplify(0.0001)).export(f)
        n = tm.load(f)
        print(k, n.is_volume, n.volume, len(n.split(only_watertight=False)))
        assert n.is_volume and len(n.split(only_watertight=False)) == 1


if __name__ == "__main__":
    variant()

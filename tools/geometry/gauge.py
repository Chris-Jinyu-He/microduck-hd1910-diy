"""Small separate dimensional test, dimensions in mm. Origin at servo body centre."""

import trimesh as tm
from adapt import box, cyl, totri


def gauge():
    base = 1.40
    rim = 4.04
    m = box([-19.2, -12.2, 0], [19.2, 12.2, rim]) - box(
        [-17.2, -10.2, base], [17.2, 10.2, rim + 1]
    )
    for x in (-15, 15):
        for y in (-8, 8):
            m -= cyl(x, y, -1, 5, 2.2)
    m -= cyl(-7.5, 0, -1, 5, 5.4)
    m -= box([-0.6, -5.5, -1], [11.7, 5.5, 5])
    for x, d in [(-28, 15.2), (31, 22.2)]:
        m += cyl(x, 0, 0, 2.84, d + 4)
        m -= cyl(x, 0, -1, 5, d)
    h = 28.6
    z = box([-32, h - 14, 0], [32, h + 14, base])
    # Board seat frame. Both spaces are open to save material.
    for l, r in [(-26, -13.2), (13.2, 26)]:
        z -= box([l, h - 10, -1], [r, h + 10, 2])
    for dx, dy, d in [(29, 11.5, 2.8), (10.5, 6.75, 2.25)]:
        for x in (-dx, dx):
            for y in (-dy, dy):
                z -= cyl(x, h + y, -1, 2, d)
    z -= cyl(0, h, -1, 2, 17.5)
    m += box([-17, 11.7, 0], [17, 15.0, base])
    m += z
    n = totri(m)
    n.apply_translation(-n.bounds[0])
    n.export("ready/FIT.stl")
    q = tm.load("ready/FIT.stl")
    assert q.is_volume and len(q.split()) == 1
    print(q.extents, q.volume)


if __name__ == "__main__":
    gauge()

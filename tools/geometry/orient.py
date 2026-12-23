from math import pi
from pathlib import Path

import numpy as np
import trimesh as tm
from models import layout


def flatfiles(ns):
    paths = {}
    for k, m, t in layout():
        if k not in ns:
            continue
        pick = ns[k]
        ff = sorted(m.facets, key=lambda ff: -m.area_faces[ff].sum())[pick]
        rot = tm.geometry.align_vectors(m.face_normals[ff[0]], [0, 0, -1])
        m.apply_transform(rot)
        if m.extents[0] < m.extents[1]:
            m.apply_transform(tm.transformations.rotation_matrix(pi / 2, [0, 0, 1]))
        m.apply_translation(-m.bounds[0])
        path = Path("flat" + str(pick)) / (k + ".stl")
        path.parent.mkdir(exist_ok=True)
        m.export(path)
        print(
            path,
            m.extents.round(1),
            "contact area",
            round(m.area_faces[np.max(m.triangles[:, :, 2], axis=1) < 0.18].sum()),
        )
        paths[k] = str(path)
    return paths

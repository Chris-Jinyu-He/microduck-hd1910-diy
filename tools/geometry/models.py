import json
import xml.etree.ElementTree as ET
import zipfile
from functools import lru_cache
from pathlib import Path

import numpy as np
import trimesh as tm


def xf(s):
    m = np.eye(4)
    if s:
        m[:3] = np.fromstring(s, dtype=float, sep=" ").reshape(4, 3).T
    return m


def layout(fname="src/FT.3mf"):
    with zipfile.ZipFile(fname) as archive:
        yield from components(archive)


def components(z):
    assert z.testzip() is None
    x = ET.fromstring(z.read("3D/3dmodel.model"))
    assert x.get("unit") == "millimeter"
    items = {
        int(j.get("objectid")): xf(j.get("transform"))
        for j in x.findall("./{*}build/{*}item")
    }

    @lru_cache(None)
    def meshes(name):
        tree = ET.fromstring(z.read(name.lstrip("/")))
        d = {}
        for ob in tree.findall(".//{*}object"):
            v = np.array(
                [[float(a.get(k)) for k in "xyz"] for a in ob.findall(".//{*}vertex")]
            )
            f = np.array(
                [
                    [int(a.get(k)) for k in ("v1", "v2", "v3")]
                    for a in ob.findall(".//{*}triangle")
                ]
            )
            d[int(ob.get("id"))] = tm.Trimesh(v, f, process=False)
        return d

    for ob in x.findall("./{*}resources/{*}object"):
        ix = int(ob.get("id"))
        pos = items[ix]
        for sub, co in enumerate(ob.findall(".//{*}component")):
            nm = next(val for k, val in co.attrib.items() if k.endswith("}path"))
            mesh = meshes(nm)[int(co.get("objectid"))].copy()
            mat = pos @ xf(co.get("transform"))
            tag = str(ix) + (chr(97 + sub) if ix in (27, 30, 33) else "")
            yield tag, mesh, mat


def extract():
    Path("mesh").mkdir(exist_ok=True)
    d = {}
    for key, m, t in layout():
        local = m.extents.round(2)
        m.apply_transform(t)
        off = m.bounds[0].copy()
        m.apply_translation(-off)
        m.export("mesh/" + key + ".stl")
        print(
            key,
            local,
            m.extents.round(2),
            round(m.volume),
            len(m.faces),
            m.is_volume,
            round(off[2], 3),
            np.round(off[:2], 1),
        )
        d[key] = {
            "matrix": t.tolist(),
            "xyz": off.tolist(),
            "source_extent": local.tolist(),
        }
    Path("positions.json").write_text(json.dumps(d, indent=1))


if __name__ == "__main__":
    extract()

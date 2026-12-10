"""A two-colour model as one .3mf: one object made of two parts (e.g. a label's plate and its letters).

Slicers (OrcaSlicer, Bambu Studio, PrusaSlicer) open an object with components as one object with parts, so each
part can get its own filament. ``Metadata/model_settings.config`` (the OrcaSlicer/Bambu Studio format) already puts
part 1 on filament 1 and part 2 on filament 2.
"""
from __future__ import annotations

import re
import struct
import zipfile
from pathlib import Path
from xml.sax.saxutils import quoteattr

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
 <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
 <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>
 <Default Extension="config" ContentType="text/xml"/>
</Types>
"""
RELS = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
 <Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>
</Relationships>
"""


def read_stl(path: Path) -> list[tuple[float, float, float]]:
    """The corners of every triangle (3 per triangle), from a binary or text STL."""
    data = Path(path).read_bytes()
    if len(data) >= 84:
        n = struct.unpack("<I", data[80:84])[0]
        if 84 + n * 50 == len(data):
            out = []
            for i in range(n):
                v = struct.unpack_from("<9f", data, 84 + i * 50 + 12)
                out += [v[0:3], v[3:6], v[6:9]]
            return out
    nums = re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data)
    return [(float(a), float(b), float(c)) for a, b, c in nums]


def _mesh(corners) -> str:
    index: dict[tuple, int] = {}
    verts: list[str] = []
    tris: list[str] = []
    for i in range(0, len(corners) - 2, 3):
        ids = []
        for c in corners[i:i + 3]:
            key = tuple(round(x, 5) for x in c)
            if key not in index:
                index[key] = len(verts)
                verts.append(f'<vertex x="{key[0]:g}" y="{key[1]:g}" z="{key[2]:g}"/>')
            ids.append(index[key])
        if len(set(ids)) == 3:
            tris.append(f'<triangle v1="{ids[0]}" v2="{ids[1]}" v3="{ids[2]}"/>')
    return f"<mesh><vertices>{''.join(verts)}</vertices><triangles>{''.join(tris)}</triangles></mesh>"


def write(out: Path, name: str, parts: list[tuple[str, Path]]) -> None:
    """Write ``out`` with one object called ``name`` made of ``parts`` ((part name, STL path), filament 1, 2, ...)."""
    objs, comps, cfg = [], [], []
    for i, (pname, stl) in enumerate(parts, start=1):
        objs.append(f'<object id="{i}" type="model">{_mesh(read_stl(stl))}</object>')
        comps.append(f'<component objectid="{i}"/>')
        cfg.append(f'  <part id="{i}" subtype="normal_part">\n'
                   f'   <metadata key="name" value={quoteattr(pname)}/>\n'
                   f'   <metadata key="extruder" value="{i}"/>\n  </part>')
    top = len(parts) + 1
    model = ('<?xml version="1.0" encoding="UTF-8"?>\n'
             '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n'
             ' <metadata name="Application">Spoolmill</metadata>\n'
             f' <resources>{"".join(objs)}<object id="{top}" type="model" name={quoteattr(name)}>'
             f'<components>{"".join(comps)}</components></object></resources>\n'
             f' <build><item objectid="{top}"/></build>\n</model>\n')
    config = ('<?xml version="1.0" encoding="UTF-8"?>\n<config>\n'
              f' <object id="{top}">\n  <metadata key="name" value={quoteattr(name)}/>\n'
              '  <metadata key="extruder" value="1"/>\n' + "\n".join(cfg) + "\n </object>\n</config>\n")
    tmp = Path(str(out) + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", RELS)
        z.writestr("3D/3dmodel.model", model)
        z.writestr("Metadata/model_settings.config", config)
    tmp.replace(out)

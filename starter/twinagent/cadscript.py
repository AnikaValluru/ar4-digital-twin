"""The FreeCAD scripts the CAD agent runs: one parametric part per link, the gripper, and the assembly.

A link's part is the box twin/layout.py describes (the same box twin/build.py uses until the mesh exists). Its
document holds a spreadsheet labeled kDB whose rows are the kDB quantities the box is made from: the link's
section_width and its joint's dh_a or dh_d, each with its reference in A, its value in mm in B (with an alias),
and the unit in C. The box's Length, Width and Height and its placement are FreeCAD expressions of those
aliases, so a change in the kDB reaches the part through the sheet, and twin-sync finds no typed copy of a
kDB number.

The scripts run inside FreeCAD, through the MCP server's execute_python, and print one line, TWIN_CAD and a
JSON result, that the agent's tool reads. They write only under /work/.home/out, where FreeCAD may write.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

from twin_tools import kdb as K

MARK = "TWIN_CAD "
OUT = "/work/.home/out"  # in the container
REPO = Path(__file__).resolve().parents[2]


def _layout():
    if "ar4_layout" in sys.modules:
        return sys.modules["ar4_layout"]
    spec = importlib.util.spec_from_file_location("ar4_layout", REPO / "twin" / "layout.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ar4_layout"] = mod
    spec.loader.exec_module(mod)
    return mod


def dh_row(n: int) -> tuple[float, float, float, float]:
    """Joint n's DH row in SI: theta_offset and alpha in rad, d and a in m."""
    page = f"joints/j{n}.md"
    return (K.si(page, "dh_theta_offset"), K.si(page, "dh_alpha"), K.si(page, "dh_d"), K.si(page, "dh_a"))


def box_for(kdb: Path, stem: str):
    """The layout box for a link page's stem (base, link-1 ... link-6), from the kDB, in mm."""
    L = _layout()
    K.use(kdb)
    w = K.si(f"links/{stem}.md", "section_width") * 1000
    if stem == "base":
        return L.base_box(dh_row(1)[2] * 1000, w)
    n = int(stem.split("-")[1])
    _, alpha, d, a = dh_row(n)
    return L.link_box(n, a * 1000, d * 1000, alpha, w)


def link_script(kdb: Path, stem: str) -> str:
    box = box_for(kdb, stem)
    rows = [(alias, ref, round(value, 9)) for alias, ref, value in box.rows]
    spans = [(s.lo_expr, s.size_expr) for s in box.spans]
    return f'''
import json, os
import FreeCAD as App
import Mesh
os.makedirs({OUT!r}, exist_ok=True)
stem = {stem!r}
name = stem.replace("-", "_")
for d in list(App.listDocuments().values()):
    if d.Name == name:
        App.closeDocument(d.Name)
doc = App.newDocument(name)
sheet = doc.addObject("Spreadsheet::Sheet", "kDB")
sheet.Label = "kDB"
for i, (alias, ref, value) in enumerate({rows!r}, start=1):
    sheet.set(f"A{{i}}", ref)
    sheet.set(f"B{{i}}", repr(value))
    sheet.setAlias(f"B{{i}}", alias)
    sheet.set(f"C{{i}}", "mm")
doc.recompute()
box = doc.addObject("Part::Box", "Box")
box.Label = stem + "_box"
spans = {spans!r}
for prop, (lo, size) in zip(("Length", "Width", "Height"), spans):
    box.setExpression(prop, size)
for axis, (lo, size) in zip("xyz", spans):
    box.setExpression(f"Placement.Base.{{axis}}", lo)
doc.recompute()
fcstd = os.path.join({OUT!r}, stem + ".FCStd")
mesh = os.path.join({OUT!r}, stem + ".stl")
doc.saveAs(fcstd)
Mesh.export([box], mesh)
bb = box.Shape.BoundBox
bound = sorted(p for p, _ in box.ExpressionEngine)
print({MARK!r} + json.dumps({{"stem": stem, "fcstd": fcstd, "mesh": mesh, "volume": box.Shape.Volume,
       "size": [bb.XLength, bb.YLength, bb.ZLength], "lo": [bb.XMin, bb.YMin, bb.ZMin], "bound": bound,
       "invalid": [o.Label for o in doc.Objects if not o.isValid()]}}))
'''


GRIPPER_PAGE = "grippers/gripper.md"
GRIPPER_DIMS = ("base_length", "base_width", "base_height", "carriage_length", "carriage_width", "carriage_height",
                "jaw_thickness", "jaw_width", "jaw_length")


def gripper_rows(kdb: Path) -> list[tuple[str, str, float]]:
    """The gripper's sizes as (alias, reference, value in mm), from its kDB page."""
    K.use(kdb)
    return [(name, f"/{GRIPPER_PAGE}#{name}", round(K.si(GRIPPER_PAGE, name) * 1000, 9)) for name in GRIPPER_DIMS]


# Each box of the gripper, in the gripper's frame as twin/build.py builds it (z out of the gripper, jaws along x,
# closed so they meet at x = 0): its Length, Width, Height and the corner Placement.Base, as kDB expressions.
GRIPPER_BOXES = {
    "base": ("kDB.base_length", "kDB.base_width", "kDB.base_height",
             "-kDB.base_length / 2", "-kDB.base_width / 2", "0"),
    "carriage": ("kDB.carriage_length", "kDB.carriage_width", "kDB.carriage_height",
                 "-kDB.carriage_length / 2", "-kDB.carriage_width / 2", "kDB.base_height"),
    "jaw1": ("kDB.jaw_thickness", "kDB.jaw_width", "kDB.jaw_length",
             "0", "-kDB.jaw_width / 2", "kDB.base_height + kDB.carriage_height"),
    "jaw2": ("kDB.jaw_thickness", "kDB.jaw_width", "kDB.jaw_length",
             "-kDB.jaw_thickness", "-kDB.jaw_width / 2", "kDB.base_height + kDB.carriage_height"),
}


def gripper_script(kdb: Path) -> str:
    """cad/gripper/gripper.FCStd: the base, carriage and two closed jaws, every size bound to the kDB sheet."""
    rows = gripper_rows(kdb)
    return f'''
import json, os
import FreeCAD as App
import Mesh
os.makedirs({OUT!r}, exist_ok=True)
for d in list(App.listDocuments().values()):
    if d.Name == "gripper":
        App.closeDocument(d.Name)
doc = App.newDocument("gripper")
sheet = doc.addObject("Spreadsheet::Sheet", "kDB")
sheet.Label = "kDB"
for i, (alias, ref, value) in enumerate({rows!r}, start=1):
    sheet.set(f"A{{i}}", ref)
    sheet.set(f"B{{i}}", repr(value))
    sheet.setAlias(f"B{{i}}", alias)
    sheet.set(f"C{{i}}", "mm")
doc.recompute()
boxes = []
for name, (length, width, height, x, y, z) in {GRIPPER_BOXES!r}.items():
    box = doc.addObject("Part::Box", name)
    box.Label = "gripper_" + name
    for prop, expr in (("Length", length), ("Width", width), ("Height", height),
                       ("Placement.Base.x", x), ("Placement.Base.y", y), ("Placement.Base.z", z)):
        box.setExpression(prop, expr)
    boxes.append(box)
doc.recompute()
fcstd = os.path.join({OUT!r}, "gripper.FCStd")
mesh = os.path.join({OUT!r}, "gripper.stl")
doc.saveAs(fcstd)
Mesh.export(boxes, mesh)
print({MARK!r} + json.dumps({{"fcstd": fcstd, "mesh": mesh, "placed": [b.Label for b in boxes],
       "sizes": {{b.Label: [b.Shape.BoundBox.XLength, b.Shape.BoundBox.YLength, b.Shape.BoundBox.ZLength] for b in boxes}},
       "bound": {{b.Label: len(b.ExpressionEngine) for b in boxes}},
       "invalid": [o.Label for o in doc.Objects if not o.isValid()]}}))
'''


def assembly_script(kdb: Path, stems: list[str]) -> str:
    """cad/ar4.FCStd: each link's solid, as an object labeled with its stem, placed at its DH frame at q = 0, and
    the gripper from cad/gripper/gripper.FCStd on link 6's flange (frame 6), as twin/build.py mounts it."""
    L = _layout()
    K.use(kdb)
    frames = L.dh_frames([(t, al, d * 1000, a * 1000) for t, al, d, a in (dh_row(n) for n in range(1, 7))])
    placed = {}
    for stem in stems:
        n = 0 if stem == "base" else int(stem.split("-")[1])
        placed[stem] = [v for row in frames[n] for v in row]
    flange = [v for row in frames[6] for v in row]
    return f'''
import json, os
import FreeCAD as App
import Part
os.makedirs({OUT!r}, exist_ok=True)
for d in list(App.listDocuments().values()):
    App.closeDocument(d.Name)
doc = App.newDocument("ar4")
placed = {placed!r}
for stem, m in placed.items():
    part = App.openDocument(os.path.join("/work/cad", stem + ".FCStd"))
    solids = [o for o in part.Objects if o.TypeId == "Part::Box"]
    shape = Part.makeCompound([solids[0].Shape.copy()])  # keeps the box's own placement inside the compound
    App.closeDocument(part.Name)
    App.setActiveDocument(doc.Name)
    obj = doc.addObject("Part::Feature", stem.replace("-", "_"))
    obj.Label = stem
    obj.Shape = shape
    obj.Placement = App.Placement(App.Matrix(*m))
gpath = "/work/cad/gripper/gripper.FCStd"
if os.path.isfile(gpath):
    part = App.openDocument(gpath)
    shape = Part.makeCompound([o.Shape.copy() for o in part.Objects if o.TypeId == "Part::Box"])
    App.closeDocument(part.Name)
    App.setActiveDocument(doc.Name)
    obj = doc.addObject("Part::Feature", "gripper")
    obj.Label = "gripper"
    obj.Shape = shape
    obj.Placement = App.Placement(App.Matrix(*{flange!r}))
    placed["gripper"] = {flange!r}
doc.recompute()
fcstd = os.path.join({OUT!r}, "ar4.FCStd")
doc.saveAs(fcstd)
print({MARK!r} + json.dumps({{"fcstd": fcstd, "placed": sorted(placed),
       "origins": {{o.Label: [o.Placement.Base.x, o.Placement.Base.y, o.Placement.Base.z] for o in doc.Objects}}}}))
'''


def parse(result) -> dict:
    """The TWIN_CAD line of an execute_python result: blwfish answers {"success": true, "result": "<stdout>"}."""
    text = result if isinstance(result, str) else json.dumps(result)
    try:
        body = json.loads(text)
        if isinstance(body, dict) and "result" in body:
            text = str(body["result"])
    except ValueError:
        pass
    for line in text.splitlines():
        if line.strip().startswith(MARK):
            return json.loads(line.strip()[len(MARK):])
    raise ValueError(f"the FreeCAD script printed no {MARK.strip()} line: {text[:400]}")

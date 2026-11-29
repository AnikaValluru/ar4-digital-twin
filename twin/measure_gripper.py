"""Measure the servo gripper's STEP files, the one CAD source the course allows (for the gripper only).

Run it in the project container, where FreeCAD is installed:

    docker/run.sh freecadcmd twin/measure_gripper.py

It opens each part's STEP file from Annin's AR4-Servo-Gripper-CAD.zip, measures its solid's bounding box,
and writes kdb/documents/gripper-step-measurements.csv: one row per quantity, with the file it was measured
from and how. Ingest that CSV like any other source. A part's extents are sorted largest first, since a STEP
part's own axes say nothing about how it sits in the gripper:

    base, carriage   <part>_length >= <part>_width >= <part>_height   (the twin stacks them: base, then carriage)
    jaw              jaw_length >= jaw_width >= jaw_thickness         (the twin's jaws open along their thickness)

GRIPPER_CAD overrides where the STEP files are; GRIPPER_CSV where the CSV goes.
"""

import csv
import hashlib
import os
from pathlib import Path

import Part  # FreeCAD

REPO = Path(__file__).resolve().parent.parent
CAD = Path(os.environ.get("GRIPPER_CAD", REPO / "kdb" / "documents" / "gripper-cad" / "AR4 Servo Gripper CAD"))
OUT = Path(os.environ.get("GRIPPER_CSV", REPO / "kdb" / "documents" / "gripper-step-measurements.csv"))
PARTS = {  # quantity name prefix -> STEP file, and the names of its extents, largest first
    "base": ("AR4_SG1_base.STEP", ("length", "width", "height")),
    "carriage": ("AR4_SG1_carriage.STEP", ("length", "width", "height")),
    "jaw": ("AR4_SG1_jaw1.STEP", ("length", "width", "thickness")),
}
METHOD = "FreeCAD {version}: Part.read, then the bounding box of the shape; extents sorted largest first"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def main() -> None:
    import FreeCAD
    version = ".".join(FreeCAD.Version()[:3])
    rows = []
    for prefix, (name, labels) in PARTS.items():
        path = CAD / name
        shape = Part.read(str(path))
        box = shape.BoundBox
        extents = sorted((box.XLength, box.YLength, box.ZLength), reverse=True)
        for label, value in zip(labels, extents):
            rows.append({"part": "Gripper", "quantity": f"{prefix}_{label}", "value": f"{value:.2f}", "unit": "mm",
                         "file": f"AR4-Servo-Gripper-CAD.zip/AR4 Servo Gripper CAD/{name}", "sha256_16": sha(path),
                         "method": METHOD.format(version=version)})
        rows.append({"part": "Gripper", "quantity": f"{prefix}_volume", "value": f"{shape.Volume / 1000:.3f}",
                     "unit": "cm^3", "file": f"AR4-Servo-Gripper-CAD.zip/AR4 Servo Gripper CAD/{name}",
                     "sha256_16": sha(path), "method": METHOD.format(version=version).replace("bounding box", "volume")})
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {len(rows)} measurements to {OUT}")
    for r in rows:
        print(f"  {r['quantity']:<18} {r['value']:>9} {r['unit']}")


main()

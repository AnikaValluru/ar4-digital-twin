"""Materials, unit checks, the second pass for missed values, and derived formula quantities."""

import datetime as dt

from kdb_tools.testing import make_pdf, make_xlsx

from twinagent import derive, ingest, pages
from twinagent.ingest import Found, FromCell, FromText, MadeOf

NOW = dt.datetime(2026, 11, 28, 12, 0, tzinfo=dt.timezone.utc)
ALU = "This manual shows the construction of the robot using aluminum for the main structural parts."


def cell(entity, page_type, name, number, unit, c, sheet="S"):
    return FromCell(entity=entity, page_type=page_type, name=name, number=number, unit=unit, value=str(number),
                    cell=c, sheet=sheet)


def test_a_material_sentence_links_the_part_to_its_material_page(tmp_path):
    root = tmp_path / "kdb"
    doc = root / "documents" / "ar4-manual.pdf"
    make_pdf(doc, [[(72, 700, ALU)]])
    made = MadeOf(entity="Link 2", page_type="Link", material="Aluminum", quote=ALU, page=1)
    w = pages.write_pages(root, doc, Found(made_of=[made]), now=NOW)
    fm, body = pages.read(root / "links/link-2.md")
    assert fm["material"] == "/materials/aluminum.md"
    assert fm["material_source"] in {s["id"] for s in fm["sources"]}
    assert "[Aluminum](/materials/aluminum.md)[^" in body
    assert not [f for f in w.ground.findings if f.level == "error"]
    # the only error left is that the Material page does not exist yet
    assert {f.rule for f in w.validate.findings if f.level == "error"} <= {"ar4.link", "ar4.required"}


def test_a_quantity_with_the_wrong_kind_of_unit_is_sent_back_and_never_written(tmp_path):
    bad = Found(from_text=[FromText(entity="Gripper", page_type="Gripper", name="jaw_stroke", number=45, unit="deg",
                                    quote="x", page=1)])
    assert ingest.wrong_units(bad) and "servo" not in ingest.wrong_units(bad)[0].split(":")[0]
    root = tmp_path / "kdb"
    doc = root / "documents" / "m.pdf"
    make_pdf(doc, [[(72, 700, "x")]])
    w = pages.write_pages(root, doc, bad, now=NOW)
    assert w.pages == [] and w.skipped


def test_the_second_pass_asks_only_for_what_some_parts_have_and_others_lack(tmp_path):
    out = Found(from_cells=[cell("J1", "Joint", "dh_a", 64.2, "mm", "E13"), cell("J1", "Joint", "dh_d", 169.77, "mm", "D13"),
                            cell("J2", "Joint", "upper_limit", 90, "deg", "A5")])
    missed = ingest.gaps(out, tmp_path)
    assert any(m.startswith("J2 (Joint): dh_a, dh_d") for m in missed)
    assert not any("velocity_limit" in m for m in missed)


def kdb_for_derive(tmp_path):
    root = tmp_path / "kdb"
    sheet = root / "documents" / "s.xlsx"
    make_xlsx(sheet, {"S": [["a"], [10], [4], [0.39], [5], [14], [35], [25], [0.13]]})
    found = Found(from_cells=[
        cell("J1", "Gearbox", "ratio", 10, "1", "A2"), cell("J1", "Gearbox", "pulley_ratio", 4, "1", "A3"),
        cell("J1", "Motor", "holding_torque", 0.39, "N m", "A4"),
        cell("J1", "Gearbox", "max_permissible_torque", 5, "N m", "A5"),
        cell("Gripper", "Gripper", "jaw_stroke", 14, "mm", "A6"),
        cell("Gripper", "Gripper", "servo_open_angle", 35, "deg", "A7"),
        cell("Gripper servo", "Motor", "stall_torque", 25, "kg cm", "A8"),
        cell("Gripper servo", "Motor", "seconds_per_60deg", 0.13, "s", "A9"),
        cell("J1", "Joint", "upper_limit", 170, "deg", "A2")])
    pages.write_pages(root, sheet, found, now=NOW)
    return root


def test_derive_writes_formulas_the_profile_recomputes(tmp_path):
    root = kdb_for_derive(tmp_path)
    out, reports = derive.derive(root, now=NOW)
    q = pages.read(root / "joints/j1.md")[0]["quantities"]["effort_limit"]
    # motor: 0.39 * 10 * 4 = 15.6; gearbox: 5 * 4 = 20, so the motor sets it
    assert abs(q["value"] - 15.6) < 1e-9 and q["unit"] == "N m" and "/motors/j1.md#holding_torque" in q["formula"]
    assert any("set by the motor" in n for n in out.notes)
    g = pages.read(root / "grippers/gripper.md")[0]["quantities"]
    r = 0.014 / (35 * 3.141592653589793 / 180)
    assert abs(g["jaw_force"]["value"] - 25 * 0.0980665 / (2 * r)) < 1e-9
    assert abs(g["jaw_speed"]["value"] - (3.141592653589793 / 3) / 0.13 * r) < 1e-9
    formula_errors = [f for r_ in reports for f in r_.findings if f.rule == "ar4.formula"]
    assert not formula_errors
    assert any("joints/j2.md#effort_limit" in m for m in out.missing)


def test_derive_is_idempotent_and_keeps_a_stated_value(tmp_path):
    root = kdb_for_derive(tmp_path)
    derive.derive(root, now=NOW)
    before = (root / "joints/j1.md").read_text()
    out, _ = derive.derive(root, now=NOW + dt.timedelta(days=1))
    assert (root / "joints/j1.md").read_text() == before
    assert not any(w.startswith("joints/j1.md") for w in out.written)


def sheet_pdf(path):
    make_pdf(path, [[(72, 700, "SPECIFICATION"), (72, 680, "HOLDING TORQUE w/o GEARBOX (Nm)"), (300, 680, "0.39"),
                     (72, 660, "MAX.PERMISSIBLE TORQUE(Nm)"), (300, 660, "5"),
                     (400, 500, "0.39"), (420, 480, "5"),  # the same numbers elsewhere on the drawing
                     (72, 400, "Density at 20 °C"), (80, 385, "2.70")]])


def table(name, row, value, number, unit, entity="J1", page_type="Motor", table="SPECIFICATION"):
    return ingest.FromTable(entity=entity, page_type=page_type, name=name, number=number, unit=unit, page=1,
                            table=table, row=row, column="value", value=value)


def test_a_table_value_is_found_beside_its_row_and_grounds(tmp_path):
    from twinagent.tables import locate
    import pdfplumber
    root = tmp_path / "kdb"
    doc = root / "documents" / "motor-j1.pdf"
    sheet_pdf(doc)
    with pdfplumber.open(doc) as pdf:
        box, _ = locate(pdf.pages[0], "HOLDING TORQUE w/o GEARBOX (Nm)", "0.39")
        assert box is not None and box[0] > 250 and box[0] < 350  # the one on its row, not the decoy at x=400
        below, _ = locate(pdf.pages[0], "Density at 20 °C", "2.70")
        assert below is not None
        none, why = locate(pdf.pages[0], "STEP ANGLE", "1.8")
        assert none is None and why
    found = Found(from_tables=[
        table("holding_torque", "HOLDING TORQUE w/o GEARBOX (Nm)", "0.39", 0.39, "N m"),
        table("max_permissible_torque", "MAX.PERMISSIBLE TORQUE(Nm)", "5", 5, "N m", page_type="Gearbox"),
        table("density", "Density at 20 °C", "2.70", 2.70, "g/cm^3", entity="Aluminum", page_type="Material",
              table="Reference data")])
    w = pages.write_pages(root, doc, found, now=NOW)
    assert sorted(w.pages) == ["gearboxes/j1.md", "materials/aluminum.md", "motors/j1.md"]
    assert not [f for r in (w.validate, w.ground) for f in r.findings if f.level == "error" and f.rule != "ar4.required"]
    src = pages.read(root / "motors/j1.md")[0]["sources"][0]
    assert src["row_label"] == "HOLDING TORQUE w/o GEARBOX (Nm)" and src["value"] == "0.39"
    assert src["table"] == 1 and src["row"] == 2 and src["column"] == 2


def test_a_table_value_off_its_row_or_not_its_number_is_sent_back(tmp_path):
    from kdb_tools.agent import Chunk
    doc = tmp_path / "motor-j1.pdf"
    sheet_pdf(doc)
    chunk = Chunk(doc, [1])
    assert not ingest.table_problems(chunk, Found(from_tables=[table("holding_torque", "HOLDING TORQUE w/o GEARBOX (Nm)", "0.39", 0.39, "N m")]))
    bad = ingest.table_problems(chunk, Found(from_tables=[
        table("holding_torque", "HOLDING TORQUE w/o GEARBOX (Nm)", "0.39", 0.93, "N m"),
        table("step_angle", "STEP ANGLE", "1.8", 1.8, "deg")]))
    assert len(bad) == 2 and "does not say" in bad[0] and "not on page 1" in bad[1]


def test_the_second_pass_also_asks_for_parts_already_in_the_kdb(tmp_path):
    root = tmp_path / "kdb"
    for n in (4, 5):
        (root / "joints").mkdir(parents=True, exist_ok=True)
        (root / "joints" / f"j{n}.md").write_text(f"---\ntype: Joint\ntitle: J{n}\nquantities: {{}}\n---\n")
    out = Found(from_cells=[cell("J2", "Joint", "dh_a", 305, "mm", "E14"), cell("J3", "Joint", "dh_a", 0, "mm", "E15")])
    missed = ingest.gaps(out, root)
    assert any(m.startswith("J4 (Joint): dh_a") for m in missed) and any(m.startswith("J5") for m in missed)


def test_a_motor_current_is_not_a_holding_torque():
    bad = Found(from_text=[FromText(entity="J6", page_type="Motor", name="holding_torque", number=1.0, unit="A",
                                    quote="x", page=1)]) if "A" in ingest.UNITS else None
    if bad is not None:
        assert ingest.wrong_units(bad)
    ok = Found(from_text=[FromText(entity="J6", page_type="Motor", name="holding_torque", number=0.125, unit="N m",
                                   quote="x", page=1)])
    assert not ingest.wrong_units(ok)


def test_a_rotated_pdf_is_refused_and_unrotate_makes_its_highlights_line_up(tmp_path):
    import pdfplumber
    import pypdf
    import pytest
    from kdb_tools.ground import ground
    root = tmp_path / "kdb"
    doc = root / "documents" / "motor-j1.pdf"
    sheet_pdf(doc)
    w = pypdf.PdfWriter(clone_from=pypdf.PdfReader(doc))
    w.pages[0].rotate(270)
    w.write(doc)
    assert ingest.rotated_pages(doc) == [1]
    with pytest.raises(ingest.RotatedPdf):
        ingest.ingest(root, doc, cfg=None)
    assert ingest.unrotate(doc) == 1 and ingest.rotated_pages(doc) == []
    found = Found(from_tables=[table("holding_torque", "HOLDING TORQUE w/o GEARBOX (Nm)", "0.39", 0.39, "N m")])
    w = pages.write_pages(root, doc, found, now=NOW)
    assert w.pages == ["motors/j1.md"]
    assert not [f for f in ground(root).findings if f.level == "error"]


def test_a_one_part_datasheet_is_never_asked_about_other_parts(tmp_path):
    root = tmp_path / "kdb"
    for n in (4, 5, 6):
        (root / "gearboxes").mkdir(parents=True, exist_ok=True)
        (root / "gearboxes" / f"j{n}.md").write_text(f"---\ntype: Gearbox\ntitle: J{n}\nquantities: {{}}\n---\n")
    one = Found(from_cells=[cell("J1", "Gearbox", "max_permissible_torque", 5, "N m", "A5")])
    assert ingest.gaps(one, root) == []


def test_drop_removes_a_wrong_value_and_its_source(tmp_path):
    root = kdb_for_derive(tmp_path)
    assert pages.drop(root, "gearboxes/j1.md", "max_permissible_torque", "read from another joint's datasheet", now=NOW)
    fm = pages.read(root / "gearboxes/j1.md")[0]
    assert "max_permissible_torque" not in fm["quantities"] and len(fm["sources"]) == 2
    assert "Dropped" in (root / "log.md").read_text()
    assert not pages.drop(root, "gearboxes/j1.md", "max_permissible_torque", "again", now=NOW)

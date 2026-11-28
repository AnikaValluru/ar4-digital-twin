"""write_pages turns what the ingest agent found into kDB pages that pass okf-validate and okf-ground."""

import datetime as dt

from kdb_tools.testing import make_pdf, make_xlsx

from twinagent import pages
from twinagent.ingest import Found, FromCell, FromText

NOW = dt.datetime(2026, 11, 27, 12, 0, tzinfo=dt.timezone.utc)
SENTENCE = "Joint 2 travels from -42 to 90 degrees."


def text(**kw):
    out = dict(entity="J2", page_type="Joint", name="upper_limit", number=90, unit="deg", quote=SENTENCE, page=1)
    out.update(kw)
    return FromText(**out)


def cell(**kw):
    out = dict(entity="J2", page_type="Joint", name="dh_a", number=305, unit="mm", value="305", cell="C3", sheet="DH")
    out.update(kw)
    return FromCell(**out)


def manual(root):
    path = root / "documents" / "ar4-manual.pdf"
    make_pdf(path, [[(72, 700, SENTENCE)]])
    return path


def dh(root):
    path = root / "documents" / "ar4-dh.xlsx"
    make_xlsx(path, {"DH": [["joint", "d", "a"], ["J1", 169.77, 64.2], ["J2", 0, 305]]})
    return path


def errors(written):
    return [f for r in (written.validate, written.ground) for f in r.findings if f.level == "error"]


def test_a_quote_becomes_a_quantity_with_its_source_and_highlight(tmp_path):
    root = tmp_path / "kdb"
    doc = manual(root)
    w = pages.write_pages(root, doc, Found(from_text=[text(), text(name="lower_limit", number=-42)]), now=NOW)
    assert w.pages == ["joints/j2.md"] and w.added == 2
    fm, body = pages.read(root / "joints/j2.md")
    assert fm["quantities"]["upper_limit"] == {"value": 90, "unit": "deg", "source": "ar4-manual-p1"}
    assert len(fm["sources"]) == 1  # both limits cite the one sentence
    assert fm["parent"] == "/links/link-1.md" and fm["child"] == "/links/link-2.md"
    assert "[^ar4-manual-p1]" in body
    assert (root / "annotated" / "ar4-manual.pdf").is_file()
    # the source is grounded: the quote is in its bbox and highlighted
    assert not [f for f in w.ground.findings if f.level == "error"]
    # the only validate errors left are the quantities and links no document has given yet
    assert {f.rule for f in errors(w)} <= {"ar4.required", "ar4.link"}


def test_a_cell_becomes_a_quantity_and_documents_merge_on_one_page(tmp_path):
    root = tmp_path / "kdb"
    pages.write_pages(root, manual(root), Found(from_text=[text()]), now=NOW)
    w = pages.write_pages(root, dh(root), Found(from_cells=[cell(entity="Joint 2")]), now=NOW)
    fm, _ = pages.read(root / "joints/j2.md")
    assert set(fm["quantities"]) == {"upper_limit", "dh_a"}
    assert fm["quantities"]["dh_a"]["source"] == "ar4-dh-dh-c3"
    assert {"resource": "/documents/ar4-dh.xlsx", "sheet": "DH", "cell": "C3"}.items() <= fm["sources"][1].items()
    assert not [f for f in w.ground.findings if f.level == "error"]


def test_a_clash_keeps_the_first_value_and_is_logged(tmp_path):
    root = tmp_path / "kdb"
    pages.write_pages(root, dh(root), Found(from_cells=[cell()]), now=NOW)
    w = pages.write_pages(root, dh(root), Found(from_cells=[cell(number=64.2, value="64.2", cell="C2")]), now=NOW)
    fm, _ = pages.read(root / "joints/j2.md")
    assert fm["quantities"]["dh_a"]["value"] == 305
    assert len(fm["sources"]) == 1  # the source for the rejected value is not left behind
    assert w.kept and "Clash" in (root / "log.md").read_text()


def test_an_unchanged_page_keeps_its_stamp(tmp_path):
    root = tmp_path / "kdb"
    pages.write_pages(root, dh(root), Found(from_cells=[cell()]), now=NOW)
    before = (root / "joints/j2.md").read_text()
    w = pages.write_pages(root, dh(root), Found(from_cells=[cell()]), now=NOW + dt.timedelta(days=1))
    assert w.pages == [] and (root / "joints/j2.md").read_text() == before


def test_index_and_log_pass_validate(tmp_path):
    root = tmp_path / "kdb"
    w = pages.write_pages(root, dh(root), Found(from_cells=[cell()]), now=NOW)
    rules = {f.rule for f in w.validate.findings}
    assert not rules & {"project.index", "project.log", "okf.log", "okf.index", "project.generated",
                        "project.source", "project.citation"}
    assert "- [J2](joints/j2.md)" in (root / "index.md").read_text()
    assert "## 2026-11-27" in (root / "log.md").read_text()


def test_part_names_map_to_one_page():
    assert pages.stem("J2", "Joint") == pages.stem("Joint 2", "Joint") == pages.stem("joint-2", "Joint") == "j2"
    assert pages.stem("J3", "Motor") == "j3"
    assert pages.stem("Link 2", "Link") == "link-2"
    assert pages.stem("Aluminum 6061", "Material") == "aluminum-6061"

"""Writing kDB pages from what the ingest agent found.

Each number the agent found becomes a quantity on its part's page, such as joints/j2.md, with the
source it came from on the same page: a sentence in a PDF (page, quote, bbox, and a highlight in
kdb/annotated/) or a spreadsheet cell (sheet, cell, value). A part that several documents describe
gets one page; a later document adds the quantities that page lacks and never overwrites one it
has. A clash is written to log.md instead, so you can decide which source is right.

index.md lists every page, and log.md gets one entry per ingest, newest first.
"""

from __future__ import annotations

import copy
import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path

import pdfplumber
import yaml
from kdb_tools import bundle as B
from kdb_tools import sheet as S
from kdb_tools.annotate import highlight
from kdb_tools.ground import ground
from kdb_tools.locate import find_quote
from kdb_tools.report import Report
from kdb_tools.validate import validate
from twin_tools.profile import REQUIRED
from twin_tools.units import kind as unit_kind

# page type -> the folder its pages live in
FOLDERS = {"Joint": "joints", "Link": "links", "Motor": "motors", "Gearbox": "gearboxes",
           "Material": "materials", "Gripper": "grippers"}
# per-joint parts share the joint's stem, so motors/j2.md and gearboxes/j2.md go with joints/j2.md
PER_JOINT = {"Joint", "Motor", "Gearbox"}
# frontmatter keys in the order they are written
ORDER = ("type", "title", "aliases", "parent", "child", "material", "material_source", "quantities", "sources", "contested_by", "generated")


@dataclass
class Written:
    """What one call of write_pages did."""

    pages: list[str] = field(default_factory=list)  # pages created or changed, from the bundle root
    added: int = 0  # quantities added
    kept: list[str] = field(default_factory=list)  # clashes: an existing quantity kept over a different new one
    skipped: list[str] = field(default_factory=list)  # findings that could not be placed in the document
    validate: Report | None = None
    ground: Report | None = None

    @property
    def errors(self) -> int:
        return sum(r.errors for r in (self.validate, self.ground) if r is not None)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def stem(entity: str, page_type: str) -> str:
    """The page stem for a part: J2, joint 2 and Joint-2 give j2; Link 2 gives link-2; anything else its slug."""
    s = slug(entity)
    if page_type in PER_JOINT and (m := re.fullmatch(r"(?:j|joint|axis)-?(\d+)", s)):
        return f"j{m.group(1)}"
    if page_type == "Link" and (m := re.fullmatch(r"(?:l|link)-?(\d+)", s)):
        return f"link-{m.group(1)}"
    if page_type == "Link" and s in ("link-0", "l0", "base-link"):
        return "base"
    return s


def title_for(entity: str, page_type: str, page_stem: str) -> str:
    if page_type == "Joint" and page_stem.startswith("j"):
        return page_stem.upper()
    if page_type in ("Motor", "Gearbox") and re.fullmatch(r"j\d+", page_stem):
        return f"{page_stem.upper()} {page_type.lower()}"
    if page_type == "Link":
        return page_stem.replace("-", " ").title()
    return entity.strip()


def resource_of(root: Path, document: Path) -> str:
    try:
        rel = document.resolve().relative_to(root.resolve())
    except ValueError:
        raise ValueError(f"{document} is not inside the kDB at {root}; copy it into {root}/documents/ and ingest that copy")
    return "/" + rel.as_posix()


def read(path: Path) -> tuple[dict, str]:
    if not path.is_file():
        return {}, ""
    fm, body = B.split_frontmatter(path.read_text(encoding="utf-8"))
    return fm or {}, body


def render(fm: dict) -> str:
    """The page text: frontmatter in a fixed key order, then a body listing each quantity with its citation."""
    ordered = {k: fm[k] for k in ORDER if k in fm}
    ordered.update({k: v for k, v in fm.items() if k not in ordered})
    head = yaml.safe_dump(ordered, sort_keys=False, allow_unicode=True, width=1000)
    sources = {s["id"]: s for s in fm.get("sources", [])}
    lines = [f"# {fm.get('title', '')}", ""]
    if fm.get("material"):
        cite = f"[^{fm['material_source']}]" if fm.get("material_source") else ""
        name = Path(str(fm["material"])).stem.replace("-", " ").title()
        lines.append(f"- material: [{name}]({fm['material']}){cite}")
    for name, q in (fm.get("quantities") or {}).items():
        if "source" in q:
            lines.append(f"- {name}: {q['value']} {q['unit']}[^{q['source']}]")
        elif "formula" in q:
            lines.append(f"- {name}: {q['value']} {q['unit']}, computed as `{q['formula']}`")
    cited = [q["source"] for q in (fm.get("quantities") or {}).values() if "source" in q]
    if fm.get("material_source"):
        cited.insert(0, fm["material_source"])
    if cited:
        lines.append("")
    for sid in dict.fromkeys(cited):
        s = sources.get(sid, {})
        if "cell" in s:
            where = f"{s['sheet']}!{s['cell']}" if s.get("sheet") else s["cell"]
            lines.append(f"[^{sid}]: {s['resource']}, cell {where}")
        elif "row_label" in s:
            lines.append(f"[^{sid}]: {s['resource']}, page {s.get('page')}, {s.get('table_title')}: {s.get('row_label')}")
        else:
            lines.append(f"[^{sid}]: {s.get('resource')}, page {s.get('page')}")
    return f"---\n{head}---\n\n" + "\n".join(lines) + "\n"


def content(fm: dict) -> dict:
    """Everything that counts as a page's content: all of it but its generated stamp."""
    return {k: v for k, v in fm.items() if k != "generated"}


def joint_links(page_stem: str) -> dict:
    """A joint jN turns link N about link N-1 (frame N-1); link 0 is the base."""
    m = re.fullmatch(r"j(\d+)", page_stem)
    if not m:
        return {}
    n = int(m.group(1))
    return {"parent": "/links/base.md" if n == 1 else f"/links/link-{n - 1}.md", "child": f"/links/link-{n}.md"}


def new_id(taken: set[str], base: str) -> str:
    sid, k = base, 2
    while sid in taken:
        sid, k = f"{base}-{k}", k + 1
    taken.add(sid)
    return sid


def same_source(a: dict, b: dict) -> bool:
    keys = (("resource", "sheet", "cell") if "cell" in b else ("resource", "page", "row_label", "value") if "row_label" in b
            else ("resource", "page", "quote"))
    return all(a.get(k) == b.get(k) for k in keys)


def write_index(root: Path) -> bool:
    pages = sorted(B.load(root).concepts, key=lambda p: p.rel)
    by_folder: dict[str, list[B.Page]] = {}
    for p in pages:
        by_folder.setdefault(p.rel.split("/")[0] if "/" in p.rel else "", []).append(p)
    lines = ["# AR4 kDB", "", "Every page of the kDB, by kind of part.", ""]
    for folder, group in by_folder.items():
        lines += [f"## {folder.title() or 'Other'}", ""]
        lines += [f"- [{(p.frontmatter or {}).get('title', p.rel)}]({p.rel})" for p in group]
        lines.append("")
    text = "\n".join(lines)
    path = root / "index.md"
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return False
    path.write_text(text, encoding="utf-8")
    return True


def write_log(root: Path, entry: str, today: str) -> None:
    path = root / "log.md"
    text = path.read_text(encoding="utf-8") if path.is_file() else "# Log\n\nOne entry per ingest, newest first.\n"
    first = re.search(r"^## .*$", text, re.MULTILINE)
    if first and first.group(0).strip() == f"## {today}":
        at = first.end()
        text = text[:at] + f"\n\n{entry}" + text[at:]
    else:
        at = first.start() if first else len(text)
        head = text[:at].rstrip("\n") + "\n\n"
        text = head + f"## {today}\n\n{entry}\n\n" + text[at:].lstrip("\n")
    path.write_text(text.rstrip("\n") + "\n", encoding="utf-8")


def write_pages(root: Path, document: Path, found, actor: str = "twinagent ingest",
                now: dt.datetime | None = None, check: bool = True) -> Written:
    """Add what the ingest agent found in document to the kDB at root, then check the pages it wrote."""
    root = Path(root)
    now = now or dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    resource = resource_of(root, document)
    doc = slug(document.stem)
    out = Written()

    # Group the findings by the page they belong on.
    items = ([(f, "text") for f in found.from_text] + [(f, "cell") for f in found.from_cells]
             + [(f, "table") for f in getattr(found, "from_tables", [])]
             + [(f, "made") for f in getattr(found, "made_of", [])])
    by_page: dict[str, list] = {}
    for f, kind in items:
        folder = FOLDERS.get(f.page_type)
        want = REQUIRED.get(f.page_type, {}).get(getattr(f, "name", None))
        if kind != "made" and want is not None and unit_kind(f.unit) != want:
            out.skipped.append(f"{f.entity} {f.name} = {f.number} {f.unit}: {f.name} must be a {want}")
            continue
        if folder is None:
            out.skipped.append(f"{f.entity} {f.name}: no folder for page type {f.page_type}")
            continue
        by_page.setdefault(f"{folder}/{stem(f.entity, f.page_type)}.md", []).append((f, kind))

    marks: list[tuple] = []  # highlights to add to the annotated copy of a PDF
    pdf = pdfplumber.open(document) if document.suffix.lower() == ".pdf" else None
    try:
        for rel, group in by_page.items():
            path = root / rel
            fm, _ = read(path)
            old = copy.deepcopy(content(fm)) if fm else None
            f0 = group[0][0]
            fm.setdefault("type", f0.page_type)
            fm.setdefault("title", title_for(f0.entity, f0.page_type, Path(rel).stem))
            if fm["type"] == "Joint":
                for k, v in joint_links(Path(rel).stem).items():
                    fm.setdefault(k, v)
            quantities = fm.setdefault("quantities", {})
            sources = fm.setdefault("sources", [])
            taken = {s["id"] for s in sources}

            for f, kind in group:
                if kind == "made" or kind == "text":
                    boxes = find_quote(pdf.pages[f.page - 1], f.quote) if pdf and 1 <= f.page <= len(pdf.pages) else []
                    if not boxes:
                        out.skipped.append(f"{rel} {getattr(f, 'name', 'material')}: quote not found on page {f.page}: {f.quote!r}")
                        continue
                if kind == "table":
                    from .tables import locate_with_label, position
                    box, why, label = (locate_with_label(pdf.pages[f.page - 1], f.row, f.value) if pdf and 1 <= f.page <= len(pdf.pages)
                                       else (None, "no such page", None))
                    if box is None:
                        out.skipped.append(f"{rel} {f.name}: {why}")
                        continue
                    row, column = position(pdf.pages[f.page - 1], box, label)
                    source = {"resource": resource, "page": f.page, "table": 1, "row": row, "column": column,
                              "value": f.value, "bbox": box, "table_title": f.table, "row_label": f.row}
                    base = f"{doc}-p{f.page}-t"
                elif kind == "cell":
                    source = {"resource": resource, "cell": f.cell, "value": f.value}
                    if f.sheet:
                        source["sheet"] = f.sheet
                    base = slug(f"{doc}-{f.sheet or ''}-{f.cell}")
                else:
                    source = {"resource": resource, "page": f.page, "quote": f.quote, "bbox": boxes[0]}
                    base = f"{doc}-p{f.page}"

                existing = next((s for s in sources if same_source(s, source)), None)
                if existing is not None:
                    sid = existing["id"]
                else:
                    sid = new_id(taken, base)
                    sources.append({"id": sid, **source})
                    if kind == "table":
                        marks.append((f.page, f.value, sid, source["bbox"]))
                    elif kind != "cell":
                        marks.append((f.page, f.quote, sid, source["bbox"]))

                if kind == "made":
                    ref = f"/materials/{slug(f.material)}.md"
                    if not fm.get("material"):
                        fm["material"], fm["material_source"] = ref, sid
                        out.added += 1
                    elif fm["material"] != ref:
                        out.kept.append(f"{rel} material: kept {fm['material']}, {resource} gives {ref} ({sid})")
                    continue

                q = {"value": f.number, "unit": f.unit, "source": sid}
                have = quantities.get(f.name)
                if have is None:
                    quantities[f.name] = q
                    out.added += 1
                elif (have.get("value"), have.get("unit")) != (f.number, f.unit):
                    out.kept.append(f"{rel} {f.name}: kept {have.get('value')} {have.get('unit')}, "
                                    f"{resource} gives {f.number} {f.unit} ({sid})")

            # drop sources nothing cites, such as one added for a clash that was not kept
            cited = {q.get("source") for q in quantities.values()} | {fm.get("material_source")}
            fm["sources"] = [s for s in sources if s["id"] in cited]
            if old is not None and content(fm) == old:
                continue  # unchanged: leave the file and its generated stamp alone
            fm["generated"] = {"by": actor, "at": now.isoformat()}
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(render(fm), encoding="utf-8")
            out.pages.append(rel)
    finally:
        if pdf is not None:
            pdf.close()

    kept_ids = {s["id"] for rel in out.pages for s in read(root / rel)[0].get("sources", [])}
    marks = [m for m in marks if m[2] in kept_ids]
    if marks:
        found_marks = highlight(document, root / "annotated" / document.name, marks)
        out.skipped += [f"no highlight placed for {m[2]}" for m, ok in zip(marks, found_marks) if not ok]

    write_index(root)
    lines = [f"- Ingested `{resource}` with {actor}: {out.added} new quantities"
             + (f" on {', '.join(out.pages)}." if out.pages else ", no pages changed.")]
    lines += [f"  - Clash: {k}" for k in out.kept]
    lines += [f"  - Skipped: {s}" for s in out.skipped]
    write_log(root, "\n".join(lines), now.date().isoformat())

    if check and out.pages:
        out.validate = validate(root, pages=out.pages)
        out.ground = ground(root, pages=out.pages)
    return out


def drop(root: Path, page: str, name: str, why: str, actor: str = "twinagent drop",
         now: dt.datetime | None = None) -> bool:
    """Remove a wrong quantity from a page, and its source if nothing else cites it; logged with the reason. A later
    ingest can then add the right value."""
    root = Path(root)
    now = now or dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    path = root / page
    fm, _ = read(path)
    q = (fm.get("quantities") or {}).pop(name, None)
    if q is None:
        return False
    cited = {x.get("source") for x in fm["quantities"].values()} | {fm.get("material_source")}
    fm["sources"] = [s for s in fm.get("sources", []) if s["id"] in cited]
    fm["generated"] = {"by": actor, "at": now.isoformat()}
    path.write_text(render(fm), encoding="utf-8")
    write_log(root, f"- Dropped `{page}` {name} = {q.get('value')} {q.get('unit')}: {why}", now.date().isoformat())
    return True

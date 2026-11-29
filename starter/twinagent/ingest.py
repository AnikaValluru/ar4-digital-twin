"""ingest <document>: read the manual, a datasheet or a spreadsheet and add its numbers to the kDB.

What the starter does: it reads a PDF a few pages at a time, or a spreadsheet one sheet at a time,
with the extraction agent from kdb-tools. Its output is typed quantities, each with a unit from
twin_tools.units. A quantity read from text is a kdb_tools.agent.Quote and one read from a
spreadsheet is a kdb_tools.agent.CellValue, so the agent sends back any quote that is not on its
page and any cell that does not hold its value. What is yours: better instructions, which pages
to read, tables in the PDFs, merging the same part across documents, formulas for derived values
such as a joint's velocity limit, and writing the kDB pages, index, log and highlights.
"""

from __future__ import annotations

import time

import pdfplumber
from pathlib import Path
from typing import Literal

from kdb_tools import guard
from kdb_tools.agent import CellValue, Chunk, Quote, extraction_agent, pdf_chunks, sheet_chunks
from kdb_tools.config import Config, model_from, settings_from
from kdb_tools.sheet import SUFFIXES as SHEETS
from pydantic import BaseModel, Field
from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.exceptions import ModelHTTPError, UnexpectedModelBehavior, UsageLimitExceeded
from twin_tools.profile import REQUIRED
from twin_tools.units import UNITS, kind

from .pages import Written, write_pages

Unit = Literal[tuple(UNITS)]


class Stated(BaseModel):
    entity: str = Field(description="the part the number belongs to, named as the document names it, such as J2")
    page_type: Literal["Joint", "Link", "Motor", "Gearbox", "Material", "Gripper"]
    name: str = Field(description="the quantity in snake_case, such as upper_limit, rated_torque, ratio or density")
    number: float = Field(description="the number the document states")
    unit: Unit = Field(description="its unit, written exactly as in the list")


class FromText(Quote, Stated):
    pass


class FromCell(CellValue, Stated):
    pass


class FromTable(Stated):
    """A number from a table in a PDF, such as a datasheet's spec table."""
    page: int = Field(description="the PDF page, counted from 1")
    table: str = Field(description="the table's title or heading as printed, such as SPECIFICATION")
    row: str = Field(description="the row's label copied exactly as printed, such as HOLDING TORQUE w/o GEARBOX (Nm)")
    column: str = Field(description="the column's heading as printed, or value if the table has one value column")
    value: str = Field(description="the cell exactly as printed, such as 0.39")


class MadeOf(Quote):
    entity: str = Field(description="the part, named as in the instructions, such as Link 2, base or Gripper")
    page_type: Literal["Link", "Gripper"]
    material: str = Field(description="the material, named as in the instructions, such as Aluminum or PETG")


class Found(BaseModel):
    from_text: list[FromText] = Field(default_factory=list)
    from_cells: list[FromCell] = Field(default_factory=list)
    from_tables: list[FromTable] = Field(default_factory=list, description="numbers from tables in a PDF")
    made_of: list[MadeOf] = Field(default_factory=list, description="what a part is made of, with the sentence that says so")


INSTRUCTIONS = """\
You read part of a document about the Annin Robotics AR4 MK4 robot arm and return every number that a
simulation of the arm needs. Return nothing you are unsure of: a wrong number is worse than a missing one.

Name each part the same way every time:
- the six joints J1 to J6 (page_type Joint); a motor or gearbox by the joint it drives, as J1 to J6
  (page_type Motor or Gearbox). A datasheet whose file name names a joint, such as motor-j2.pdf, is the
  datasheet of that joint's motor and gearbox.
- the links: base for the fixed base, then Link 1 to Link 6 (page_type Link), where link n is the part
  joint n turns
- the materials Aluminum and PETG (page_type Material). The arm's aluminum is Aluminum, and an aluminum
  6061 datasheet gives its density. The servo gripper is Gripper; its servo is Gripper servo (page_type Motor).

Use these quantity names where they fit:
- Joint: lower_limit, upper_limit (angles), velocity_limit (angular speed), effort_limit (torque), and its
  row of the standard DH table: dh_theta_offset, dh_alpha (angles), dh_d, dh_a (lengths)
- Gearbox: ratio and pulley_ratio (unit "1"), total_reduction (unit "1"), max_permissible_torque (torque at
  the gearbox output)
- Motor: holding_torque (without the gearbox), step_angle; Gripper servo: stall_torque, and its speed as
  seconds per 60 degrees, seconds_per_60deg (unit s)
- Material: density; Link: mass, and dimensions such as length, width, height, bore_diameter
- Gripper: jaw_stroke (the travel of one jaw, a length), servo_open_angle (the servo's angle when open)
Anything else: a short snake_case name. A quantity whose name is listed must have a unit of its kind: a
servo's travel in degrees is servo_open_angle, never jaw_stroke.

A joint whose range is given as one number, such as +/-170 degrees, gives two quantities: lower_limit -170 and
upper_limit 170, both citing the same sentence. A spreadsheet label such as "J1 * ( -170 / 170 )" gives
the joint's lower_limit -170 and upper_limit 170 in deg, both citing that cell. A DH table has one row for
each of J1 to J6: return all four values of every row. Give each number in the unit the document uses:
angles in a DH table written as radians (1.5707963... is pi/2) have unit rad, and its d and a are in mm. A
spreadsheet's "motor gear box ratio" for a joint is that joint's Gearbox ratio, and its "pulley ratio" a
Gearbox quantity pulley_ratio.

When the document says what a part is made of, return it in made_of with that sentence: the arm's main
structure in aluminum is the base and Link 1 to Link 6, seven entries each made of Aluminum; gripper parts printed in
PETG make the Gripper of PETG.

Cite each number: from a PDF sentence, that sentence copied word for word, and its page number (from_text);
from a table in a PDF, such as a datasheet's spec table, the page, the table's title, the row's label copied
exactly as printed, the column, and the cell's value as printed (from_tables), never a whole row as a quote;
from a spreadsheet, the cell that holds the number and the value exactly as the cell shows it. A density in
kg/dm^3 is the same number in g/cm^3. Every answer is checked
automatically, and anything that does not match the document is sent back to you, so do not call find_quote,
find_value or find_cell for every number: use them only when you are unsure where a number is."""  # yours to improve


# The kind of unit each named quantity must have: the ar4 profile's, and the names these instructions add.
KINDS = {t: dict(q) for t, q in REQUIRED.items()}
KINDS.setdefault("Gearbox", {}).update(pulley_ratio="ratio", total_reduction="ratio", max_permissible_torque="torque")
KINDS.setdefault("Motor", {}).update(holding_torque="torque", stall_torque="torque", seconds_per_60deg="time",
                                     step_angle="angle")
KINDS["Gripper"].update(servo_open_angle="angle")


def wrong_units(found: Found) -> list[str]:
    """Quantities the ar4 profile requires whose unit is of the wrong kind, such as a jaw_stroke in degrees."""
    out = []
    for q in [*found.from_text, *found.from_cells, *found.from_tables]:
        want = KINDS.get(q.page_type, {}).get(q.name)
        if want is not None and kind(q.unit) != want:
            out.append(f"{q.entity} {q.name} = {q.number} {q.unit}: {q.name} must be a {want}, but {q.unit} is "
                       f"a {kind(q.unit)}. Use another name for it, or drop it")
    return out


def table_problems(chunk: Chunk, found: Found) -> list[str]:
    """Table values that are not next to their row label on the page they cite, or do not say their number."""
    if not found.from_tables:
        return []
    if chunk.document.suffix.lower() != ".pdf":
        return ["from_tables is for tables in a PDF; cite a spreadsheet's cells in from_cells"]
    from .tables import locate, number_in
    out = []
    with pdfplumber.open(chunk.document) as pdf:
        for t in found.from_tables:
            if chunk.pages and t.page not in chunk.pages:
                out.append(f"{t.name}: page {t.page} is not in this part of the document (pages {chunk.pages})")
                continue
            if not 1 <= t.page <= len(pdf.pages):
                out.append(f"{t.name}: there is no page {t.page}")
                continue
            if not number_in(t.value, t.number):
                out.append(f"{t.name}: the value {t.value!r} does not say {t.number}")
                continue
            box, why = locate(pdf.pages[t.page - 1], t.row, t.value)
            if box is None:
                out.append(f"{t.name}: {why}")
    return out


def make_agent(model, root: Path | None = None, settings: dict | None = None) -> Agent[Chunk, Found]:
    """The chunk agent. Given the kDB root, it can also call find_quote, find_value, find_cell and check_pages."""
    agent = extraction_agent(model, Found, INSTRUCTIONS, root=root, settings=settings)

    @agent.output_validator
    def units_fit_their_names(ctx: RunContext[Chunk], out: Found) -> Found:
        problems = wrong_units(out) + table_problems(ctx.deps, out)
        if problems:
            raise ModelRetry("These quantities have a unit of the wrong kind. Fix them and return everything again:\n"
                             + "\n".join(problems))
        return out

    return agent


def gaps(found: Found, root: Path) -> list[str]:
    """Quantities this chunk gave for some parts of a type but not for others, which their pages lack too: a DH
    table read for J1 to J3 only, say. The other parts are those the chunk named and, when it named several of a
    type, those of that type already in the kDB; a document about one part, such as one motor's datasheet, is
    never asked about another. Quantities the chunk gave for no part are not asked for, since most documents hold only some of a
    part's numbers."""
    from .pages import FOLDERS, read, stem
    have: dict[str, dict[str, set[str]]] = {}  # page type -> part -> names returned
    for q in [*found.from_text, *found.from_cells, *found.from_tables]:
        have.setdefault(q.page_type, {}).setdefault(stem(q.entity, q.page_type), set()).add(q.name)
    out = []
    for page_type, parts in sorted(have.items()):
        returned = set().union(*parts.values())
        folder = root / FOLDERS[page_type]
        known = set()
        if len(parts) >= 2:  # a table of several parts, such as a DH table: ask about the other parts too
            known = {p.stem for p in folder.glob("*.md")} if folder.is_dir() else set()
            if page_type in ("Joint", "Motor", "Gearbox"):
                known = {k for k in known if k[:1] == "j" and k[1:].isdigit()}
        for part in sorted(set(parts) | known):
            on_page = set(read(folder / f"{part}.md")[0].get("quantities") or {})
            missing = sorted(returned - parts.get(part, set()) - on_page)
            if missing:
                out.append(f"{part.upper() if page_type in ('Joint', 'Motor', 'Gearbox') else part} ({page_type}): "
                           f"{', '.join(missing)}")
    return out


def parse_pages(text: str) -> list[int]:
    """Page numbers from text such as 6,46-48,72."""
    out: list[int] = []
    for part in text.split(","):
        a, _, b = part.strip().partition("-")
        out += range(int(a), int(b or a) + 1)
    return sorted(set(out))


def chosen_pdf_chunks(document: Path, pages: list[int], pages_per_chunk: int = 3):
    """Like pdf_chunks, but only the chosen pages: each run of consecutive pages, at most pages_per_chunk at a time."""
    with pdfplumber.open(document) as doc:
        pages = [n for n in pages if 1 <= n <= len(doc.pages)]
        texts = {n: doc.pages[n - 1].extract_text() or "" for n in pages}
    runs: list[list[int]] = []
    for n in pages:
        if runs and n == runs[-1][-1] + 1 and len(runs[-1]) < pages_per_chunk:
            runs[-1].append(n)
        else:
            runs.append([n])
    for run in runs:
        yield Chunk(document, run), "\n".join(f"=== page {n} ===\n{texts[n]}" for n in run)


def chunks(document: Path, pages_per_chunk: int = 3, pages: list[int] | None = None):
    if document.suffix.lower() in SHEETS:
        return sheet_chunks(document)
    if pages:
        return chosen_pdf_chunks(document, pages, pages_per_chunk)
    return pdf_chunks(document, pages_per_chunk)


WAITS = (15, 30, 60, 120, 240)  # seconds to wait before each retry of a busy model


class DailyLimit(RuntimeError):
    """The account's free-model requests for today are used up: retrying cannot help until midnight UTC."""


def run_with_retry(agent, prompt: str, chunk: Chunk, sleep=time.sleep):
    """Run the agent on one chunk, waiting and retrying while the model is rate-limited or down."""
    for attempt, wait in enumerate((*WAITS, None)):
        try:
            return agent.run_sync(prompt, deps=chunk).output
        except ModelHTTPError as e:
            body = str(e.body)
            if e.status_code == 429 and "per-day" in body.replace(" ", "-").lower():
                raise DailyLimit("today's free-model requests are used up; they reset at 00:00 UTC "
                                 "(7 pm New York), or add credit to raise the limit") from e
            if wait is None or not (e.status_code == 429 or e.status_code >= 500):
                raise
            print(f"  model busy ({e.status_code}), retrying in {wait} s", flush=True)
            sleep(wait)


class RotatedPdf(ValueError):
    """A PDF with rotated pages: its highlights would land a quarter turn away from what okf-ground checks."""


def rotated_pages(document: Path) -> list[int]:
    if document.suffix.lower() != ".pdf":
        return []
    with pdfplumber.open(document) as pdf:
        return [p.page_number for p in pdf.pages if (p.rotation or 0) % 360]


def unrotate(document: Path) -> int:
    """Rewrite a PDF so that every page has rotation 0 and looks the same: the rotation is moved into the page's
    content. Returns how many pages changed."""
    from pypdf import PdfReader, PdfWriter
    writer = PdfWriter(clone_from=PdfReader(document))
    changed = 0
    for page in writer.pages:
        if (page.rotation or 0) % 360:
            page.transfer_rotation_to_content()
            changed += 1
    if changed:
        tmp = document.with_suffix(".unrotated.pdf")
        with open(tmp, "wb") as fh:
            writer.write(fh)
        tmp.replace(document)
    return changed


def ingest(root: Path, document: Path, cfg: Config, pages: list[int] | None = None, ask: str | None = None,
           sheet: str | None = None) -> Found:
    turned = rotated_pages(document)
    if turned:
        raise RotatedPdf(f"{document.name} has rotated pages ({', '.join(map(str, turned[:5]))}): highlights would "
                         f"not line up. Run: uv run twin unrotate {document} , then ingest it again")
    agent = make_agent(model_from(cfg), root, settings_from(cfg))
    found = Found()
    for n, (chunk, prompt) in enumerate(chunks(document, pages=pages), 1):
        if sheet and chunk.sheet != sheet:
            continue
        guard.check(prompt, cfg.context)
        where = f"sheet {chunk.sheet}" if chunk.sheet else f"pages {chunk.pages[0]}-{chunk.pages[-1]}" if chunk.pages else ""
        print(f"chunk {n} {where}", flush=True)
        prompt = f"Document: {document.name}\n\n{prompt}"
        if ask:
            prompt += f"\n\nIn this run: {ask}"
        try:
            out = run_with_retry(agent, prompt, chunk)
            missed = gaps(out, root)
            if missed:  # one more pass for what a long table or page often loses
                print(f"  asking again for: {'; '.join(missed)}", flush=True)
                again = run_with_retry(agent, prompt + "\n\nYou returned some numbers for these parts but not these "
                                       "quantities. Return only those that this part of the document states, with "
                                       "their evidence; return nothing for any it does not state:\n- "
                                       + "\n- ".join(missed), chunk)
                seen = {(q.entity, q.name) for q in [*out.from_text, *out.from_cells, *out.from_tables]}
                out.from_text += [q for q in again.from_text if (q.entity, q.name) not in seen]
                out.from_cells += [q for q in again.from_cells if (q.entity, q.name) not in seen]
                out.from_tables += [q for q in again.from_tables if (q.entity, q.name) not in seen]
                out.made_of += again.made_of
        except DailyLimit as e:
            print(f"stopped: {e}. Writing what was found so far.", flush=True)
            break
        except UnexpectedModelBehavior as e:  # it could not give evidence the checks accept: skip, keep the rest
            print(f"  skipped chunk {n}: the model's evidence kept failing the checks ({e})", flush=True)
            continue
        except UsageLimitExceeded as e:  # it looped on tool calls: skip, keep the rest
            print(f"  skipped chunk {n}: the model used too many requests on it ({e})", flush=True)
            continue
        found.from_tables += out.from_tables
        found.from_text += out.from_text
        found.from_cells += out.from_cells
        found.made_of += out.made_of
    written = write_pages(root, document, found, actor=f"twinagent ingest ({cfg.model})")
    report(written)
    return found


def report(written: Written) -> None:
    """Print what the ingest wrote and what the checks found on those pages."""
    print(f"{written.added} quantities added on {len(written.pages)} pages: {', '.join(written.pages) or 'none'}")
    for k in written.kept:
        print(f"CLASH    {k}")
    for s in written.skipped:
        print(f"SKIPPED  {s}")
    for r in (written.validate, written.ground):
        if r is not None and r.findings:
            r.print(as_json=False)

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
from pydantic_ai import Agent
from pydantic_ai.exceptions import ModelHTTPError
from twin_tools.units import UNITS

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


class Found(BaseModel):
    from_text: list[FromText] = Field(default_factory=list)
    from_cells: list[FromCell] = Field(default_factory=list)


INSTRUCTIONS = """\
You read part of a document about the Annin Robotics AR4 MK4 robot arm and return every number that a
simulation of the arm needs. Return nothing you are unsure of: a wrong number is worse than a missing one.

Name each part the same way every time:
- the six joints J1 to J6 (page_type Joint); a motor or gearbox by the joint it drives, as J1 to J6
  (page_type Motor or Gearbox)
- the links: base for the fixed base, then Link 1 to Link 6 (page_type Link), where link n is the part
  joint n turns
- a material by its name, such as Aluminum 6061 or PETG (page_type Material); the servo gripper as Gripper

Use these quantity names where they fit:
- Joint: lower_limit, upper_limit (angles), velocity_limit (angular speed), effort_limit (torque), and its
  row of the standard DH table: dh_theta_offset, dh_alpha (angles), dh_d, dh_a (lengths)
- Gearbox: ratio (unit "1"); Motor: rated_torque, holding_torque, max_speed, step_angle
- Material: density; Link: mass, and dimensions such as length, width, height, bore_diameter
- Gripper: jaw_stroke, jaw_force, jaw_speed
Anything else: a short snake_case name.

A joint whose range is given as one number, such as +/-170 degrees, gives two quantities: lower_limit -170 and
upper_limit 170, both citing the same sentence. A spreadsheet label such as "J1 * ( -170 / 170 )" gives
the joint's lower_limit -170 and upper_limit 170 in deg, both citing that cell. Give each number in the unit
the document uses: angles in a DH table written as radians (1.5707963... is pi/2) have unit rad, and its d and
a are in mm. A spreadsheet's "motor gear box ratio" for a joint is that joint's Gearbox ratio, and its
"pulley ratio" a Gearbox quantity pulley_ratio.

Cite each number: from a PDF, one sentence copied word for word from the page, and its page number; from a
spreadsheet, the cell that holds the number and the value exactly as the cell shows it. Use find_quote and
find_cell to check your evidence before you answer."""  # yours to improve


def make_agent(model, root: Path | None = None, settings: dict | None = None) -> Agent[Chunk, Found]:
    """The chunk agent. Given the kDB root, it can also call find_quote, find_value, find_cell and check_pages."""
    return extraction_agent(model, Found, INSTRUCTIONS, root=root, settings=settings)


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


def ingest(root: Path, document: Path, cfg: Config, pages: list[int] | None = None) -> Found:
    agent = make_agent(model_from(cfg), root, settings_from(cfg))
    found = Found()
    for n, (chunk, prompt) in enumerate(chunks(document, pages=pages), 1):
        guard.check(prompt, cfg.context)
        where = f"sheet {chunk.sheet}" if chunk.sheet else f"pages {chunk.pages[0]}-{chunk.pages[-1]}" if chunk.pages else ""
        print(f"chunk {n} {where}", flush=True)
        try:
            out = run_with_retry(agent, prompt, chunk)
        except DailyLimit as e:
            print(f"stopped: {e}. Writing what was found so far.", flush=True)
            break
        found.from_text += out.from_text
        found.from_cells += out.from_cells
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

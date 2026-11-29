"""Values from tables in PDFs: datasheets and spec sheets, whose numbers stand in rows, not sentences.

The model names the row (its label as printed), the column, and the value as printed. A drawing repeats small
numbers such as 5 all over the page, so the value is located next to its row label, not anywhere on the page: on
the label's line to its right, or below the label in its column. Its box is what the source cites and the
highlight marks, so okf-ground finds the value inside it.
"""

from __future__ import annotations

from kdb_tools.locate import find_quote

LINE_SLACK = 4.0  # points: how far a value's centre may sit from its label's line and still be on it
BELOW = 60.0  # points: how far below a column label its value may be
CELL_GAP = 8.0  # points: a wider gap between words on a line separates two table cells


def _centre_y(b):
    return (b[1] + b[3]) / 2


def locate(page, row: str, value: str) -> tuple[list[float] | None, str]:
    """The box of value next to the row label on a pdfplumber page, or None and why not."""
    box, why, _ = locate_with_label(page, row, value)
    return box, why


def locate_with_label(page, row: str, value: str):
    """Like locate, and the box of the row label the value was found by."""
    labels = find_quote(page, row, allow_gaps=True) if row.strip() else []
    values = find_quote(page, value)
    if not values:
        return None, f"the value {value!r} is not on page {page.page_number}", None
    if not labels:
        return None, f"the row label {row!r} is not on page {page.page_number}; copy it exactly as printed", None
    best, best_d, best_label = None, None, None
    for lab in labels:
        for v in values:
            same_line = abs(_centre_y(v) - _centre_y(lab)) <= LINE_SLACK + (lab[3] - lab[1]) / 2
            if same_line and v[0] >= lab[0]:
                d = max(0.0, v[0] - lab[2])
            elif v[3] <= lab[1] and lab[1] - v[3] <= BELOW and v[2] >= lab[0] and v[0] <= lab[2]:
                d = 1000.0 + (lab[1] - v[3])  # in the label's column, below it: worse than on its line
            else:
                continue
            if best_d is None or d < best_d:
                best, best_d, best_label = v, d, lab
    if best is None:
        return None, (f"the value {value!r} is on page {page.page_number}, but not on the line of {row!r} or below it; "
                      f"check the row"), None
    return best, "", best_label


def number_in(value: str, number: float) -> bool:
    """Whether the printed value says the number: 0.39 in '0.39', 5 in '5.00', 1.02 in '1.02[9.03]'."""
    import re
    for tok in re.findall(r"[-+]?\d+(?:\.\d+)?", value.replace(",", "")):
        if abs(float(tok) - float(number)) <= 1e-9 * max(1.0, abs(float(number))):
            return True
    return False


def position(page, box: list[float], label: list[float] | None = None) -> tuple[int, int]:
    """The value's row and column on the page, counted from 1: its line from the top, and its table cell on that
    line. A cell is a run of words; a gap wider than CELL_GAP starts the next one, the row label is one cell however
    it is spaced, and the value always starts its own."""
    words = page.extract_words()
    height = float(page.height)
    cy = (box[1] + box[3]) / 2  # PDF y, origin at the bottom
    lines: list[int] = []
    for t in sorted({round(w["top"]) for w in words}):  # tops within 3 points are one line
        if not lines or t - lines[-1] > 3:
            lines.append(t)
    row = 1 + sum(1 for t in lines if t < height - box[3] - 3)
    before = sorted((w for w in words if abs((height - (w["top"] + w["bottom"]) / 2) - cy) <= 4 and w["x1"] <= box[0] + 1),
                    key=lambda w: w["x0"])
    in_label = lambda w: label is not None and abs(_centre_y(label) - cy) <= 4 and w["x0"] >= label[0] - 1 and w["x1"] <= label[2] + 1
    cells, last, was_label = 0, None, False
    for w in before:
        lab = in_label(w)
        if last is None or (w["x0"] - last > CELL_GAP and not (lab and was_label)) or lab != was_label:
            cells += 1
        last, was_label = w["x1"], lab
    return row, cells + 1

"""derive: write the kDB quantities that are computed from others, as formula quantities.

A formula names its inputs as /<page>.md#<quantity> and uses only numbers and + - * / ** ( ), so the ar4 profile
recomputes it from the stated values: a formula quantity can never drift from its inputs. A formula works on the
numbers as stated, in their own units, so each input is multiplied by its factor to SI, and the result is in SI.

effort_limit (each joint, N m)
    A joint's torque is limited by whichever gives out first: the motor, at its holding torque times the total
    reduction to the joint, or the gearbox, at its maximum permissible output torque times any pulley stage after
    it. The formula is the smaller of the two; the log says which, and why.
jaw_force (gripper, N) and jaw_speed (gripper, m/s)
    The driver turns the servo through servo_open_angle to move each jaw jaw_stroke, so the pinion's effective
    radius is r = jaw_stroke / servo_open_angle (in radians). One pinion drives both jaws, so each jaw gets half
    of the servo's stall torque as force: F = stall_torque / (2 r). The servo turns 60 degrees in
    seconds_per_60deg, so a jaw moves at v = (60 degrees in rad) / seconds_per_60deg * r.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field
from pathlib import Path

from kdb_tools import bundle as B
from kdb_tools.ground import ground
from kdb_tools.validate import validate
from twin_tools.profile import evaluate
from twin_tools.units import UNITS

from .pages import read, render, write_index, write_log

GRIPPER, SERVO = "grippers/gripper.md", "motors/gripper-servo.md"


@dataclass
class Derived:
    written: list[str] = field(default_factory=list)  # "page#name = value unit"
    missing: list[str] = field(default_factory=list)  # what could not be derived, and the inputs it lacks
    notes: list[str] = field(default_factory=list)


def ref(root: Path, page: str, name: str) -> tuple[str, float] | None:
    """The quantity as a formula term in SI, '(/page.md#name * factor)', and its SI value; None if absent."""
    q = (read(root / page)[0].get("quantities") or {}).get(name)
    if not isinstance(q, dict) or q.get("unit") not in UNITS or not isinstance(q.get("value"), (int, float)):
        return None
    factor = UNITS[q["unit"]][1]
    term = f"/{page}#{name}" if factor == 1 else f"(/{page}#{name} * {factor!r})"
    return term, float(q["value"]) * factor


def put(root: Path, page: str, name: str, formula: str, unit: str, out: Derived, actor: str, now: dt.datetime) -> None:
    """Write name = formula on page, with the value the profile recomputes from it; keep a quantity with a source."""
    path = root / page
    fm, _ = read(path)
    if not fm:
        out.missing.append(f"{page}#{name}: no page {page}")
        return
    have = (fm.get("quantities") or {}).get(name)
    if isinstance(have, dict) and "source" in have:
        out.notes.append(f"{page}#{name}: kept the stated value {have.get('value')} {have.get('unit')}")
        return
    value = evaluate(B.load(root), formula) / UNITS[unit][1]
    new = {"value": value, "unit": unit, "formula": formula}
    if have == new:
        return
    fm.setdefault("quantities", {})[name] = new
    fm["generated"] = {"by": actor, "at": now.isoformat()}
    path.write_text(render(fm), encoding="utf-8")
    out.written.append(f"{page}#{name} = {value:.6g} {unit}")


def joint_effort(root: Path, n: int, out: Derived, actor: str, now: dt.datetime) -> None:
    motor, gear = f"motors/j{n}.md", f"gearboxes/j{n}.md"
    torque = ref(root, motor, "holding_torque")
    total = ref(root, gear, "total_reduction")
    ratio, pulley = ref(root, gear, "ratio"), ref(root, gear, "pulley_ratio")
    if total is None and ratio is not None:  # the reduction is the gearbox, then any pulley stage
        total = ratio if pulley is None else (f"{ratio[0]} * {pulley[0]}", ratio[1] * pulley[1])
    options = []
    if torque and total:
        options.append(("the motor", f"{torque[0]} * {total[0]}", torque[1] * total[1]))
    permissible = ref(root, gear, "max_permissible_torque")
    if permissible:
        after = pulley or ("1", 1.0)
        options.append(("the gearbox", f"{permissible[0]} * {after[0]}", permissible[1] * after[1]))
    if not options:
        need = [f"{p}#{q}" for p, q, r in ((motor, "holding_torque", torque), (gear, "ratio or total_reduction", total),
                                          (gear, "max_permissible_torque", permissible)) if r is None]
        out.missing.append(f"joints/j{n}.md#effort_limit: needs {', '.join(need)}")
        return
    which, formula, value = min(options, key=lambda o: o[2])
    others = ", ".join(f"{w} {v:.3g} N m" for w, _, v in options if w != which)
    out.notes.append(f"J{n} effort limit {value:.3g} N m is set by {which}" + (f" (vs {others})" if others else ""))
    put(root, f"joints/j{n}.md", "effort_limit", formula, "N m", out, actor, now)


def gripper(root: Path, out: Derived, actor: str, now: dt.datetime) -> None:
    stroke, angle = ref(root, GRIPPER, "jaw_stroke"), ref(root, GRIPPER, "servo_open_angle")
    torque, t60 = ref(root, SERVO, "stall_torque"), ref(root, SERVO, "seconds_per_60deg")
    radius = None if not (stroke and angle) else f"({stroke[0]} / {angle[0]})"
    if radius and torque:
        put(root, GRIPPER, "jaw_force", f"{torque[0]} / (2 * {radius})", "N", out, actor, now)
    else:
        out.missing.append(f"{GRIPPER}#jaw_force: needs {GRIPPER}#jaw_stroke, #servo_open_angle and {SERVO}#stall_torque")
    if radius and t60:
        put(root, GRIPPER, "jaw_speed", f"{math.radians(60)!r} / {t60[0]} * {radius}", "m/s", out, actor, now)
    else:
        out.missing.append(f"{GRIPPER}#jaw_speed: needs {GRIPPER}#jaw_stroke, #servo_open_angle and {SERVO}#seconds_per_60deg")


def derive(root: Path, actor: str = "twinagent derive", now: dt.datetime | None = None, check: bool = True):
    root = Path(root)
    now = now or dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    out = Derived()
    for n in range(1, 7):
        joint_effort(root, n, out, actor, now)
    gripper(root, out, actor, now)
    write_index(root)
    lines = [f"- Derived {len(out.written)} quantities with {actor}" + (": " + "; ".join(out.written) if out.written else ".")]
    lines += [f"  - {n}" for n in out.notes] + [f"  - Not derived: {m}" for m in out.missing]
    write_log(root, "\n".join(lines), now.date().isoformat())
    reports = []
    if check and out.written:
        pages = sorted({w.split("#")[0] for w in out.written})
        reports = [validate(root, pages=pages), ground(root, pages=pages)]
    return out, reports

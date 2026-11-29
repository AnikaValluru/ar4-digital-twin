"""The AR4 links' simplified shapes: one box per link, shared by twin/build.py and the CAD agent.

The manual's part drawings are pictures, so a link's shape is built from the numbers the documents state:
its joint's DH row and one cross-section width. Link n is a box in its own DH frame n, running from the origin
of frame n-1 to the origin of frame n, section_width wide on every side; the base is a box from frame 0's origin
up to joint 1's dh_d. Frame n-1's origin, written in frame n, is p = (-a, -d sin(alpha), -d cos(alpha)), so on
each axis the box runs from min(p_i, 0) - w/2 to max(p_i, 0) + w/2. The AR4's alphas are 0 and +/-pi/2, so each
axis spans a, d or neither: that is what lets a FreeCAD expression bind it to a kDB alias.

Lengths here are in millimetres, as the kDB states them and FreeCAD models them.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

AXES = "xyz"


@dataclass(frozen=True)
class Span:
    """One axis of a box: its lower end and its length, as numbers (mm) and as FreeCAD expressions."""
    lo: float
    size: float
    lo_expr: str
    size_expr: str


@dataclass(frozen=True)
class Box:
    stem: str
    spans: tuple[Span, Span, Span]
    rows: tuple[tuple[str, str, float], ...]  # (alias, kDB reference, value in mm) the expressions use

    @property
    def size(self) -> tuple[float, float, float]:
        return tuple(s.size for s in self.spans)

    @property
    def centre(self) -> tuple[float, float, float]:
        return tuple(s.lo + s.size / 2 for s in self.spans)

    @property
    def volume(self) -> float:
        x, y, z = self.size
        return x * y * z


def _span(component: float, term: str, w: float, tol: float = 1e-6) -> Span:
    """An axis on which the box runs from min(c, 0) - w/2 to max(c, 0) + w/2, where c is +term, -term or 0."""
    half = "kDB.sw / 2"
    if abs(component) < tol:
        return Span(-w / 2, w, f"-{half}", "kDB.sw")
    if component > 0:
        return Span(-w / 2, component + w, f"-{half}", f"{term} + kDB.sw")
    return Span(component - w / 2, -component + w, f"-{term} - {half}", f"{term} + kDB.sw")


def _sign(alpha: float, tol: float = 1e-6) -> tuple[int, int]:
    """sin and cos of an alpha that is 0, pi/2, -pi/2 or pi, exactly."""
    s, c = math.sin(alpha), math.cos(alpha)
    if not all(abs(v) < tol or abs(abs(v) - 1) < tol for v in (s, c)):
        raise ValueError(f"alpha {alpha} is not a multiple of pi/2, so the link is not an axis-aligned box")
    return round(s), round(c)


def link_box(n: int, a: float, d: float, alpha: float, w: float) -> Box:
    """Link n's box in frame n, from joint n's DH a and d (mm), alpha (rad) and the section width w (mm)."""
    s, c = _sign(alpha)
    joint = f"/joints/j{n}.md"
    p = (-a, -d * s, -d * c)
    terms = ("kDB.dha", "kDB.dhd", "kDB.dhd")
    spans = tuple(_span(p[i], terms[i], w) for i in range(3))
    rows = [("sw", f"/links/link-{n}.md#section_width", w)]
    used = " ".join(sp.lo_expr + sp.size_expr for sp in spans)
    if "kDB.dha" in used:
        rows.append(("dha", f"{joint}#dh_a", a))
    if "kDB.dhd" in used:
        rows.append(("dhd", f"{joint}#dh_d", d))
    return Box(f"link-{n}", spans, tuple(rows))


def base_box(d1: float, w: float) -> Box:
    """The base in frame 0: w by w, from frame 0's origin up to joint 1's dh_d."""
    spans = (Span(-w / 2, w, "-kDB.sw / 2", "kDB.sw"), Span(-w / 2, w, "-kDB.sw / 2", "kDB.sw"),
             Span(0.0, d1, "0", "kDB.dhd"))
    return Box("base", spans, (("sw", "/links/base.md#section_width", w), ("dhd", "/joints/j1.md#dh_d", d1)))


def dh_frames(rows: list[tuple[float, float, float, float]]) -> list[list[list[float]]]:
    """T_0n at q = 0 for n = 0..6, in mm, from (theta_offset rad, alpha rad, d mm, a mm) rows: the frames the
    assembly places each link at. Plain Python, so it runs inside FreeCAD too."""
    def mul(A, B):
        return [[sum(A[i][k] * B[k][j] for k in range(4)) for j in range(4)] for i in range(4)]

    T = [[1.0 if i == j else 0.0 for j in range(4)] for i in range(4)]
    out = [T]
    for theta, alpha, d, a in rows:
        ct, st, ca, sa = math.cos(theta), math.sin(theta), math.cos(alpha), math.sin(alpha)
        A = [[ct, -st * ca, st * sa, a * ct], [st, ct * ca, -ct * sa, a * st], [0.0, sa, ca, d], [0.0, 0.0, 0.0, 1.0]]
        T = mul(T, A)
        out.append(T)
    return out

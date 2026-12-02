"""The twin command: ingest, derive and cad."""

from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path

from kdb_tools import config, guard

from . import cad, derive, freecad, ingest

DEFAULT_FREECAD = ["docker/run.sh", "twin-blwfish"]


def freecad_command(path: Path) -> list[str]:
    raw = tomllib.loads(Path(path).read_text())
    return list(raw.get("freecad", DEFAULT_FREECAD))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="twin")
    p.add_argument("--kdb", type=Path, default=Path("kdb"), help="the kDB bundle")
    p.add_argument("--config", type=Path, default=Path("kdb.toml"))
    p.add_argument("--repo", type=Path, default=Path("."), help="the project repository, mounted at /work in the container")
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("ingest", help="add the numbers in one document to the kDB")
    i.add_argument("document", type=Path)
    i.add_argument("--pages", type=ingest.parse_pages, default=None,
                   help="read only these PDF pages, such as 6,46-48,72")
    i.add_argument("--sheet", default=None, help="read only this sheet of a spreadsheet, such as Sheet1")
    i.add_argument("--ask", default=None, help="an extra instruction for this run, such as which rows to read")
    dr = sub.add_parser("drop", help="remove a wrong quantity from a page, so a later ingest can add the right one")
    dr.add_argument("page", help="the page, such as gearboxes/j5.md")
    dr.add_argument("name", help="the quantity, such as max_permissible_torque")
    dr.add_argument("--why", required=True, help="the reason, written to log.md")
    u = sub.add_parser("unrotate", help="rewrite a PDF so its pages have no rotation, looking the same")
    u.add_argument("document", type=Path)
    sub.add_parser("derive", help="write the computed quantities (effort limits, jaw force and speed) as formulas")
    cs = sub.add_parser("cad-script", help="print the FreeCAD script for a link page, gripper or assembly, to run with freecadcmd")
    cs.add_argument("target", help="a Link page such as links/link-2.md, gripper, or assembly")
    c = sub.add_parser("cad", help="model one link, the gripper or the assembly in FreeCAD from the kDB")
    c.add_argument("link", help="the Link page, such as links/link-2.md, gripper, or assembly")
    args = p.parse_args(argv)
    if args.cmd == "cad-script":
        from . import cadscript
        if args.target.strip().lower() == "gripper":
            print(cadscript.gripper_script(args.kdb))
        elif args.target.strip().lower() == "assembly":
            stems = sorted(p.stem for p in (args.kdb / "links").glob("*.md"))
            print(cadscript.assembly_script(args.kdb, stems))
        else:
            print(cadscript.link_script(args.kdb, Path(args.target).stem))
        return 0
    if args.cmd == "drop":
        from .pages import drop
        ok = drop(args.kdb, args.page, args.name, args.why)
        print(f"dropped {args.page} {args.name}" if ok else f"{args.page} has no quantity {args.name}")
        return 0 if ok else 1
    if args.cmd == "unrotate":
        n = ingest.unrotate(args.document)
        print(f"{args.document}: {n} page(s) unrotated" if n else f"{args.document}: no rotated pages")
        return 0
    if args.cmd == "derive":  # needs no model
        out, reports = derive.derive(args.kdb)
        for w in out.written:
            print(f"DERIVED  {w}")
        for n in out.notes:
            print(f"NOTE     {n}")
        for m in out.missing:
            print(f"MISSING  {m}")
        for r in reports:
            if r.findings:
                r.print(as_json=False)
        return 0
    try:
        cfg = config.load(args.config)
        if args.cmd == "ingest":
            found = ingest.ingest(args.kdb, args.document, cfg, pages=args.pages, ask=args.ask, sheet=args.sheet)
            print(f"{len(found.from_text)} quantities from text, {len(found.from_cells)} from cells")
        else:
            tools = freecad.toolset(freecad_command(args.config), cwd=str(args.repo))
            target = args.link.strip().lower() if args.link.strip().lower() in ("assembly", "gripper") else "link"
            agent = cad.make_agent(config.model_from(cfg), tools, config.settings_from(cfg), target=target)
            part = cad.build_part(agent, args.repo.resolve(), args.kdb.resolve(), args.link)
            print(part.model_dump_json(indent=1))
    except NotImplementedError as e:
        print(f"twin {args.cmd}: not written yet: {e}", file=sys.stderr)
        return 2
    except (guard.PromptTooLong, config.ConfigError, ingest.RotatedPdf) as e:
        print(f"twin {args.cmd}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

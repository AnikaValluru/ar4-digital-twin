"""The CAD agent: scripts from the kDB, their expressions, and the validator that checks the mesh."""

import json
import re
import shutil
from pathlib import Path

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from twinagent import cad, cadscript

REPO = Path(__file__).resolve().parents[2]
DEV = REPO / "twin" / "dev-kdb"
STEMS = ["base"] + [f"link-{n}" for n in range(1, 7)]


def evaluate(expr: str, aliases: dict) -> float:
    return eval(re.sub(r"kDB\.(\w+)", lambda m: repr(aliases[m.group(1)]), expr), {})


@pytest.mark.parametrize("stem", STEMS)
def test_every_expression_gives_the_layout_box(stem):
    box = cadscript.box_for(DEV, stem)
    aliases = {alias: value for alias, _, value in box.rows}
    for span in box.spans:
        assert evaluate(span.lo_expr, aliases) == pytest.approx(span.lo)
        assert evaluate(span.size_expr, aliases) == pytest.approx(span.size)
    for alias, ref, _ in box.rows:
        assert re.fullmatch(r"/(links|joints)/[\w-]+\.md#\w+", ref) and alias not in ("W", "T", "A", "d")
    compile(cadscript.link_script(DEV, stem), stem, "exec")


def test_the_assembly_script_places_each_link_at_its_frame():
    code = cadscript.assembly_script(DEV, STEMS)
    compile(code, "ar4", "exec")
    placed = eval(re.search(r"placed = (\{.*?\})\n", code, re.S).group(1))
    assert sorted(placed) == sorted(STEMS)
    assert placed["base"][:4] == [1.0, 0.0, 0.0, 0.0]
    assert placed["link-1"][3] == pytest.approx(64.2) and placed["link-1"][11] == pytest.approx(169.77)


def test_the_freecad_reply_is_parsed():
    reply = json.dumps({"success": True, "result": 'note\nTWIN_CAD {"stem": "link-2", "volume": 1.0}'})
    assert cadscript.parse(reply) == {"stem": "link-2", "volume": 1.0}
    with pytest.raises(ValueError):
        cadscript.parse(json.dumps({"success": True, "result": "Code executed successfully"}))


def write_box_stl(path: Path, size):
    """A closed box mesh, as FreeCAD would export it, centred on the origin."""
    hx, hy, hz = (v / 2 for v in size)
    v = [(x, y, z) for x in (-hx, hx) for y in (-hy, hy) for z in (-hz, hz)]
    faces = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6),
             (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
    lines = ["solid box"]
    for f in faces:
        lines += ["facet normal 0 0 0", "outer loop"] + [f"vertex {v[i][0]} {v[i][1]} {v[i][2]}" for i in f]
        lines += ["endloop", "endfacet"]
    path.write_text("\n".join(lines + ["endsolid box"]) + "\n")


class FakeFreeCAD:
    """Stands in for the MCP toolset: 'runs' a link script by writing the box it describes."""

    def __init__(self, repo: Path, wrong: bool = False):
        self.repo, self.wrong, self.calls = repo, wrong, []

    async def direct_call_tool(self, name, args):
        self.calls.append(name)
        if name != "execute_python":
            return json.dumps({"success": True})
        stem = re.search(r"stem = '([\w-]+)'", args["code"]).group(1)
        box = cadscript.box_for(DEV, stem)
        size = [v * (1.5 if self.wrong else 1.0) for v in box.size]
        out = self.repo / ".home" / "out"
        out.mkdir(parents=True, exist_ok=True)
        write_box_stl(out / f"{stem}.stl", size)
        (out / f"{stem}.FCStd").write_bytes(b"PK")
        result = {"stem": stem, "fcstd": f"/work/.home/out/{stem}.FCStd", "mesh": f"/work/.home/out/{stem}.stl"}
        return json.dumps({"success": True, "result": "TWIN_CAD " + json.dumps(result)})

    # the agent registers it as a toolset; these let pydantic-ai treat it as one with no tools
    def __getattr__(self, item):
        raise AttributeError(item)


def run(tmp_path, wrong=False):
    repo = tmp_path / "repo"
    (repo / "cad").mkdir(parents=True)

    def model(messages, info):
        last = messages[-1].parts[-1]
        if getattr(last, "tool_name", None) == "build":
            r = last.content
            if isinstance(r, dict) and "fcstd" in r:
                keys = ("link", "fcstd", "mesh", "expected_volume_mm3", "expected_size_mm", "expected_through_holes")
                return ModelResponse(parts=[ToolCallPart("final_result", {k: r[k] for k in keys})])
        return ModelResponse(parts=[ToolCallPart("build", {"target": "links/link-2.md"})])

    fake = FakeFreeCAD(repo, wrong)
    agent = cad.make_agent(FunctionModel(model), toolset_of(fake))
    return repo, fake, cad.build_part(agent, repo, DEV, "links/link-2.md")


def toolset_of(fake):
    from pydantic_ai.toolsets import FunctionToolset
    ts = FunctionToolset([])
    ts.direct_call_tool = fake.direct_call_tool
    return ts


def test_a_built_part_that_matches_the_kdb_is_copied_into_cad(tmp_path):
    repo, fake, part = run(tmp_path)
    assert (repo / "cad" / "link-2.stl").is_file() and (repo / "cad" / "link-2.FCStd").is_file()
    assert fake.calls[0] == "spawn_freecad_instance" and part.expected_size_mm == [345.0, 40.0, 40.0]


def test_a_part_that_does_not_match_the_kdb_never_reaches_cad(tmp_path):
    with pytest.raises(Exception):
        run(tmp_path, wrong=True)
    assert not (tmp_path / "repo" / "cad" / "link-2.stl").exists()


def test_the_gripper_script_binds_every_box_to_the_kdb_sheet():
    code = cadscript.gripper_script(DEV)
    compile(code, "gripper", "exec")
    rows = cadscript.gripper_rows(DEV)
    aliases = {alias: value for alias, _, value in rows}
    assert aliases["jaw_length"] == pytest.approx(34.3) and len(rows) == 9
    for alias, ref, _ in rows:
        assert ref == f"/grippers/gripper.md#{alias}"
    boxes = {}
    for name, exprs in cadscript.GRIPPER_BOXES.items():
        length, width, height, x, y, z = (evaluate(e, aliases) for e in exprs)
        boxes[name] = (x, x + length, y, y + width, z, z + height)
    assert boxes["jaw1"][0] == pytest.approx(0.0) and boxes["jaw2"][1] == pytest.approx(0.0)  # closed: they meet at x = 0
    assert boxes["carriage"][4] == pytest.approx(boxes["base"][5])  # stacked
    assert boxes["jaw1"][4] == pytest.approx(boxes["carriage"][5])
    volumes = cad.gripper_boxes(DEV)
    assert volumes["base"] == pytest.approx(60.0 * 37.8 * 26.4)


def test_the_assembly_places_the_gripper_at_the_flange():
    code = cadscript.assembly_script(DEV, STEMS)
    assert "/work/cad/gripper/gripper.FCStd" in code
    flange = eval(re.search(r'placed\["gripper"\] = (\[.*?\])', code).group(1))
    assert len(flange) == 16 and flange[15] == 1.0

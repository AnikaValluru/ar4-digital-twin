"""The starter's plumbing works offline: a scripted model stands in for the server, and no FreeCAD runs."""

from pathlib import Path

import anyio
import pytest
from kdb_tools.agent import Chunk, sheet_chunks
from kdb_tools.testing import make_xlsx
from pydantic_ai import ModelRetry
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.messages import ModelResponse, RetryPromptPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.toolsets import FunctionToolset

from meshes import box, frame, write

from twinagent import cad, cli, freecad, ingest


def scripted(*outputs):
    """A model that returns each output in turn as its final answer, and records the retry prompts it saw."""
    seen, calls = [], [0]

    def respond(messages, info: AgentInfo) -> ModelResponse:
        seen.extend(p.content for m in messages for p in m.parts if isinstance(p, (RetryPromptPart, ToolReturnPart)))
        out = outputs[min(calls[0], len(outputs) - 1)]
        calls[0] += 1
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, out)])

    return FunctionModel(respond), seen


@pytest.fixture
def gears(tmp_path):
    path = tmp_path / "ar4-gears.xlsx"
    make_xlsx(path, {"Gears": [["joint", "ratio"], ["J1", 40], ["J2", 50]]})
    return path


def ratio(**kw):
    out = {"entity": "J1", "page_type": "Gearbox", "name": "ratio", "number": 40, "unit": "1",
           "value": "40", "cell": "B2", "sheet": "Gears"}
    out.update(kw)
    return out


def test_the_ingest_agent_sends_back_a_cell_that_does_not_hold_its_number(gears):
    model, seen = scripted({"from_cells": [ratio(), ratio(entity="J2", cell="B2", value="50", number=50)]},
                           {"from_cells": [ratio()]})
    chunk, prompt = next(iter(sheet_chunks(gears)))
    out = ingest.make_agent(model).run_sync(prompt, deps=chunk).output
    assert [c.entity for c in out.from_cells] == ["J1"]
    assert any("Gears!B2" in str(s) and "50" in str(s) for s in seen)


def test_a_unit_outside_the_list_is_sent_back(gears):
    model, seen = scripted({"from_cells": [ratio(unit="ratio")]}, {"from_cells": [ratio()]})
    chunk, prompt = next(iter(sheet_chunks(gears)))
    assert ingest.make_agent(model).run_sync(prompt, deps=chunk).output.from_cells[0].unit == "1"
    assert any("unit" in str(s) for s in seen)


def test_ingest_reads_a_spreadsheet_by_sheet_and_a_pdf_by_pages(gears, tmp_path):
    assert [c.sheet for c, _ in ingest.chunks(gears)] == ["Gears"]
    assert isinstance(next(iter(ingest.chunks(gears)))[0], Chunk)


def test_a_freecad_result_that_carries_an_error_is_sent_back():
    async def call(result):
        async def call_tool(name, args):
            return result
        return await freecad.flag_errors(None, call_tool, "pocket", {})

    assert anyio.run(call, '{"result": "ok"}') == '{"result": "ok"}'
    with pytest.raises(ModelRetry, match="pocket failed: no sketch"):
        anyio.run(call, '{"error": "no sketch"}')
    with pytest.raises(ModelRetry):
        anyio.run(call, {"error": "no sketch"})


def test_the_freecad_toolset_starts_the_configured_server(tmp_path):
    (tmp_path / "kdb.toml").write_text('base_url = "x"\nmodel = "m"\n')
    assert cli.freecad_command(tmp_path / "kdb.toml") == ["docker/run.sh", "twin-blwfish"]
    assert isinstance(freecad.toolset(["docker/run.sh", "twin-blwfish"]), MCPToolset)


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "kdb" / "links").mkdir(parents=True)
    (tmp_path / "kdb" / "links" / "link-2.md").write_text(
        "---\ntype: Link\ntitle: Link 2\nquantities:\n  length: {value: 280, unit: mm, source: s1}\n---\n\nLink 2.\n")
    return tmp_path


PART = {"link": "links/link-2.md", "fcstd": "/work/.home/out/link-2.FCStd", "mesh": "/work/.home/out/link-2.stl",
        "expected_volume_mm3": 32000, "expected_size_mm": [60, 60, 10], "expected_through_holes": 1}


def sent_back(messages, words):
    return [str(p.content) for m in messages for p in m.parts
            if isinstance(p, (RetryPromptPart, ToolReturnPart)) and words in str(p.content)]


def test_the_cad_agent_sends_back_files_it_did_not_write_and_copies_the_ones_it_did(repo):
    out_dir = repo / ".home" / "out"

    def respond(messages, info: AgentInfo) -> ModelResponse:
        if sent_back(messages, "do not exist"):  # the "FreeCAD" run writes the files only after being sent back
            (out_dir / "link-2.FCStd").parent.mkdir(parents=True, exist_ok=True)
            (out_dir / "link-2.FCStd").write_bytes(b"fcstd")
            write(out_dir / "link-2.stl", frame(60, 20, 10))
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, PART)])

    agent = cad.make_agent(FunctionModel(respond), FunctionToolset([]))
    out = cad.build_part(agent, repo, repo / "kdb", "links/link-2.md")
    assert out.link == "links/link-2.md"
    assert (repo / "cad" / "link-2.FCStd").read_bytes() == b"fcstd" and (repo / "cad" / "link-2.stl").is_file()


def test_the_cad_agent_sends_back_a_part_whose_mesh_differs_from_what_it_expected(repo):
    out_dir = repo / ".home" / "out"
    (out_dir / "link-2.FCStd").parent.mkdir(parents=True, exist_ok=True)
    (out_dir / "link-2.FCStd").write_bytes(b"fcstd")
    write(out_dir / "link-2.stl", box(60, 60, 10))  # the cut was lost: no hole
    seen = []

    def respond(messages, info: AgentInfo) -> ModelResponse:
        seen[:] = sent_back(messages, "does not match")
        if seen:  # fixed in "FreeCAD" after being sent back
            write(out_dir / "link-2.stl", frame(60, 20, 10))
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, PART)])

    cad.build_part(cad.make_agent(FunctionModel(respond), FunctionToolset([])), repo, repo / "kdb", "links/link-2.md")
    assert "36000.0 mm^3, not 32000.0" in seen[0] and "0 through holes, not 1" in seen[0]
    assert cad.solid.measure(repo / "cad" / "link-2.stl").through_holes == 1


def test_the_cad_agent_reads_quantities_from_the_kdb(repo):
    agent = cad.make_agent(scripted({})[0], FunctionToolset([]))
    tool = agent._function_toolset.tools["read_page"].function
    ctx = type("Ctx", (), {"deps": cad.Workspace(repo, repo / "kdb")})()
    got = tool(ctx, "links/link-2.md")
    assert got["title"] == "Link 2" and got["text"].startswith("Link 2.") and got["quantities"]["length"]["value"] == 280
    with pytest.raises(ModelRetry, match="no page"):
        tool(ctx, "links/link-9.md")


def test_ingest_writes_pages_and_reports(tmp_path, gears, capsys, monkeypatch):
    (tmp_path / "kdb.toml").write_text('base_url = "http://localhost:1/v1"\nmodel = "m"\n')
    found = ingest.Found(from_cells=[ingest.FromCell(**ratio())])
    monkeypatch.setattr(ingest, "extraction_agent", lambda *a, **k: type("A", (), {
        "output_validator": lambda self, f: f,
        "run_sync": lambda self, prompt, deps: type("R", (), {"output": found})()})())
    kdb = tmp_path / "kdb"
    doc = kdb / "documents" / gears.name
    doc.parent.mkdir(parents=True)
    doc.write_bytes(gears.read_bytes())
    assert cli.main(["--config", str(tmp_path / "kdb.toml"), "--kdb", str(kdb), "ingest", str(doc)]) == 0
    assert (kdb / "gearboxes" / "j1.md").is_file()
    assert "gearboxes/j1.md" in capsys.readouterr().out


def test_the_cad_agent_carries_the_workflow_and_the_servers_advice():
    class FakeServer(FunctionToolset):
        async def direct_call_tool(self, name, args):
            assert name == "get_usage_guidance"
            return f"advice for {args.get('topic', args['operation'])}"

    agent = cad.make_agent(scripted({})[0], FakeServer([]))
    assert anyio.run(cad.server_guidance, FakeServer([])) == "advice for strategy\n\nadvice for document\n\nadvice for measurement"
    seen = []

    def respond(messages, info: AgentInfo) -> ModelResponse:
        seen.append(messages[0].instructions)
        raise RuntimeError("stop")

    agent = cad.make_agent(FunctionModel(respond), FakeServer([]))
    with pytest.raises(RuntimeError):
        agent.run_sync("go", deps=cad.Workspace(Path("."), Path("kdb")))
    assert "spawn_freecad_instance(gui=false) once" in seen[0] and "advice for measurement" in seen[0]


def test_the_same_freecad_call_made_too_often_in_a_row_is_refused():
    guarded, made = freecad.loop_guard(repeats=3), []

    async def call_tool(name, args):
        made.append(args)
        return '{"result": "Added rectangle"}'

    async def call(args):
        return await guarded(None, call_tool, "sketch_operations", args)

    rect = {"operation": "add_rectangle", "width": 365}
    for _ in range(3):
        anyio.run(call, rect)
    with pytest.raises(ModelRetry, match="3 times in a row"):
        anyio.run(call, rect)
    anyio.run(call, dict(rect, height=60))  # a changed call goes through
    assert len(made) == 4


def _http(status, body):
    from pydantic_ai.exceptions import ModelHTTPError
    return ModelHTTPError(status_code=status, model_name="m", body=body)


def test_a_busy_model_is_retried_and_a_used_up_day_stops(gears):
    chunk, prompt = next(iter(sheet_chunks(gears)))
    calls, waits = [0], []

    class Busy:
        def run_sync(self, prompt, deps):
            calls[0] += 1
            if calls[0] < 3:
                raise _http(429, {"message": "temporarily rate-limited upstream"})
            return type("R", (), {"output": ingest.Found()})()

    assert ingest.run_with_retry(Busy(), prompt, chunk, sleep=waits.append) == ingest.Found()
    assert waits == [15, 30]

    class Done:
        def run_sync(self, prompt, deps):
            raise _http(429, {"message": "Rate limit exceeded: free-models-per-day"})

    with pytest.raises(ingest.DailyLimit):
        ingest.run_with_retry(Done(), prompt, chunk, sleep=waits.append)


def test_only_the_chosen_pages_are_read(tmp_path):
    from kdb_tools.testing import make_pdf
    pdf = tmp_path / "m.pdf"
    make_pdf(pdf, [[(72, 700, f"page {n}")] for n in range(1, 11)])
    assert ingest.parse_pages("6, 2-4,9") == [2, 3, 4, 6, 9]
    runs = [c.pages for c, _ in ingest.chunks(pdf, pages=[2, 3, 4, 5, 9, 40])]
    assert runs == [[2, 3, 4], [5], [9]]
    _, prompt = next(iter(ingest.chunks(pdf, pages=[9])))
    assert "=== page 9 ===" in prompt and "page 9" in prompt


def test_a_quantity_whose_unit_does_not_fit_its_name_is_sent_back(gears):
    wrong = ratio(entity="J1", page_type="Joint", name="upper_limit", unit="mm")
    model, seen = scripted({"from_cells": [wrong]}, {"from_cells": [ratio()]})
    chunk, prompt = next(iter(sheet_chunks(gears)))
    out = ingest.make_agent(model).run_sync(prompt, deps=chunk).output
    assert [c.name for c in out.from_cells] == ["ratio"]
    assert any("must be a angle" in str(s) for s in seen)

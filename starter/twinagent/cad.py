"""cad <link page>, cad gripper and cad assembly: model the links, the gripper and the assembly in FreeCAD from the kDB.

How this agent works: a free model is unreliable at driving FreeCAD's tools call by call (the README's runs
lost most calls to that), so the part's geometry is written as code. twinagent.cadscript turns the kDB into a
FreeCAD script (the box twin/layout.py describes, with a kDB spreadsheet and every size and placement bound
to its aliases), and the agent's build tool runs it through the FreeCAD MCP server's execute_python. The
agent runs the tool, reads its result, and answers; the output validator measures the exported mesh against
the layout box, computed separately from the kDB, and only then copies the files into cad/.

The starter's notes follow.

What the starter does: an agent with the FreeCAD MCP server's tools and a tool that reads kDB
pages. It must save the FreeCAD document, export a mesh, and state the volume, size and number of
through holes it expects, worked out from the page's quantities. The output validator measures
the mesh, sends the agent back with the measurements when they differ from what it expected, and
copies the files into cad/ only when they agree. The check cannot catch a part whose expectation
is wrong in the same way as its geometry. What is yours: instructions that make the part
parametric (a spreadsheet of dimensions bound to the sketches), stronger checks against the kDB,
and the links' frames and joint axes.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field
from pydantic_ai import Agent, ModelRetry, RunContext
from twin_tools import kdb as K

from . import cadscript, solid

CONTAINER_REPO = Path("/work")  # where docker/run.sh mounts this repository
VOLUME_TOLERANCE = 0.01  # relative; a mesh's flat facets cut a little off every curved face
SIZE_TOLERANCE = 0.5  # mm on each side of the bounding box
RETRIES = 5  # FreeCAD calls fail often while a model learns the tools


class Part(BaseModel):
    link: str = Field(description="the kDB Link page you modeled, such as links/link-2.md")
    fcstd: str = Field(description="the FreeCAD document you saved, as a path inside the container")
    mesh: str = Field(description="the STL mesh you exported, as a path inside the container")
    expected_volume_mm3: float = Field(description="the part's volume worked out from the page's quantities, in mm^3")
    expected_size_mm: list[float] = Field(min_length=3, max_length=3,
                                          description="the part's bounding box lengths along x, y and z, from the quantities, in mm")
    expected_through_holes: int = Field(ge=0, description="the number of holes that go all the way through the part")


@dataclass
class Workspace:
    repo: Path  # this repository on the host
    kdb: Path
    spawned: bool = False  # whether this run has started its FreeCAD instance


class Assembled(BaseModel):
    fcstd: str = Field(description="the assembly document the tool saved, as a path inside the container")
    placed: list[str] = Field(description="the parts placed in it: link stems and the gripper, or the gripper's boxes")


BUILD_INSTRUCTIONS = (
    "You build AR4 parts in FreeCAD. The geometry is already written as a FreeCAD script from the kDB: you do "
    "not model anything by hand and you call no other FreeCAD tool. Call build(target) once with the target you "
    "are given. If it reports a problem, read it, call build again once, and if it still fails, answer with "
    "what it reported. When it succeeds, answer with the fields of its result."
)


async def run_script(freecad, ws: Workspace, code: str) -> dict:
    """Run a cadscript script in FreeCAD through the MCP server and return its TWIN_CAD result."""
    call = freecad.direct_call_tool
    if not ws.spawned:
        try:
            await call("spawn_freecad_instance", {"gui": False})
        except Exception as e:  # an instance may already be running for this server
            if "already" not in str(e).lower():
                raise
        ws.spawned = True
    result = await call("execute_python", {"code": code})
    return cadscript.parse(result)


# How to work with the blwfish tools. These rules come from the model-driven runs on 2026-10-24, where every
# model lost most of its calls to these mistakes. The server's own advice is added to them at the start of a run.
WORKFLOW = """\
Working with the FreeCAD tools:
1. Call spawn_freecad_instance(gui=false) once, first. No other FreeCAD tool works before it. Never call it
   again: a new instance starts empty and everything built so far is lost.
2. Create the document with view_control(operation="create_document") in a call of its own. When a call
   answers "No active document", create the document; do not spawn another instance.
3. Pass only the parameters a tool's schema lists. When you are unsure how a tool is called, call
   api_introspection or get_usage_guidance(operation="find", problem="...") instead of guessing.
4. Prefer sketch_operations, partdesign_operations and part_operations to execute_python. If you do use
   execute_python, never assign a new Shape to a parametric object such as a Part::Box and then recompute:
   the recompute rebuilds it from its own parameters and your change is lost. Add a Part::Feature instead.
5. Do not use partdesign hole, fillet or chamfer: they wait for a click in the 3D view. Make a hole as a
   circle in a sketch and a pocket at least as deep as the part.
6. Save the document with view_control(operation="save_document", filename=...) and export with
   mesh_operations(operation="export_mesh", object_name=..., file_path=...), both under /work/.home/out/.
7. Before you answer, measure the solid you built with measurement_operations (get_volume and
   get_bounding_box), and when something fails use operation="find_root_cause" on it."""
GUIDANCE_TOPICS = ("document", "measurement")  # the server's tactics worth reading for building one part

INSTRUCTIONS = (
    "You model one link of the AR4 robot arm in FreeCAD through its tools. Read the link's page with "
    "read_page() and use no numbers but its quantities. Before you build, work out from the quantities the part's "
    "volume, its bounding box size and its number of through holes. Save the document and export an STL mesh under "
    "/work/.home/out/, the only place FreeCAD may write, and return their paths with what you expect. The mesh is "
    "measured, and you are sent back if it does not match."
)  # yours to improve


def host_path(ws: Workspace, path: str) -> Path:
    p = Path(path)
    return ws.repo / p.relative_to(CONTAINER_REPO) if p.is_relative_to(CONTAINER_REPO) else p


async def server_guidance(freecad) -> str:
    """blwfish's own advice: its strategy and the tactics in GUIDANCE_TOPICS, from get_usage_guidance."""
    call = getattr(freecad, "direct_call_tool", None)
    if call is None:  # not an MCP toolset, as in the tests
        return ""
    parts = []
    for args in [{"operation": "strategy"}] + [{"operation": "tactics", "topic": t} for t in GUIDANCE_TOPICS]:
        try:
            parts.append(str(await call("get_usage_guidance", args)))
        except Exception:  # an older server without the tool: run without its advice
            break
    return "\n\n".join(parts)


def make_agent(model, freecad, settings: dict | None = None, target: str = "link") -> Agent:
    """target "link" builds one link's part; "gripper" builds cad/gripper/gripper.FCStd; "assembly" builds
    cad/ar4.FCStd from the parts in cad/ and the gripper."""
    output = Part if target == "link" else Assembled
    agent = Agent(model, deps_type=Workspace, output_type=output, instructions=BUILD_INSTRUCTIONS, retries=RETRIES,
                  toolsets=[freecad], model_settings=settings or None)

    @agent.tool
    def read_page(ctx: RunContext[Workspace], page: str) -> dict:
        """A kDB page, such as links/link-2.md: its title, its text, and its quantities with their values and units."""
        K.use(ctx.deps.kdb)
        try:
            fm, body = K.page(page)
        except K.KdbError as e:
            raise ModelRetry(str(e)) from e
        quantities = fm.get("quantities") if isinstance(fm.get("quantities"), dict) else {}
        return {"title": fm.get("title"), "text": body, "quantities": quantities}

    @agent.tool
    async def build(ctx: RunContext[Workspace], target: str) -> dict:
        """Build a target in FreeCAD from the kDB: a link page such as links/link-2.md, gripper, or assembly.
        Returns what was saved and measured, with the fields of your answer."""
        try:
            if target.strip().lower() in ("gripper", "grippers/gripper.md", "cad/gripper/gripper.fcstd"):
                return await run_script(freecad, ctx.deps, cadscript.gripper_script(ctx.deps.kdb))
            if target.strip().lower() in ("assembly", "ar4", "cad/ar4.fcstd"):
                stems = sorted(p.stem for p in (ctx.deps.kdb / "links").glob("*.md"))
                missing = [s for s in stems if not (ctx.deps.repo / "cad" / f"{s}.FCStd").is_file()]
                if not (ctx.deps.repo / "cad" / "gripper" / "gripper.FCStd").is_file():
                    missing.append("gripper")
                if missing:
                    return {"problem": f"build these links first: {', '.join(missing)}"}
                return await run_script(freecad, ctx.deps, cadscript.assembly_script(ctx.deps.kdb, stems))
            stem = Path(target).stem
            box = cadscript.box_for(ctx.deps.kdb, stem)
            out = await run_script(freecad, ctx.deps, cadscript.link_script(ctx.deps.kdb, stem))
            out.update(link=f"links/{stem}.md", expected_volume_mm3=box.volume, expected_size_mm=list(box.size),
                       expected_through_holes=0)
            return out
        except (K.KdbError, ValueError, KeyError) as e:
            return {"problem": str(e)}

    if target == "link":
        @agent.output_validator
        def files_hold_the_part(ctx: RunContext[Workspace], part: Part) -> Part:
            missing = [p for p in (part.fcstd, part.mesh) if not host_path(ctx.deps, p).is_file()]
            if missing:
                raise ModelRetry(f"these files do not exist: {', '.join(missing)}. Call build, then answer with its result.")
            stem = Path(part.link).stem
            box = cadscript.box_for(ctx.deps.kdb, stem)  # what the kDB says, not what the answer claims
            expected = part.model_copy(update={"expected_volume_mm3": box.volume, "expected_size_mm": list(box.size),
                                               "expected_through_holes": 0})
            problems = mismatches(solid.measure(host_path(ctx.deps, part.mesh)), expected)
            if problems:
                raise ModelRetry("The mesh does not match the part the kDB describes: " + "; ".join(problems) +
                                 ". Call build again.")
            cad = ctx.deps.repo / "cad"
            cad.mkdir(exist_ok=True)
            for src, suffix in ((part.fcstd, ".FCStd"), (part.mesh, ".stl")):
                shutil.copyfile(host_path(ctx.deps, src), cad / f"{stem}{suffix}")
            return expected
    elif target == "gripper":
        @agent.output_validator
        def gripper_saved(ctx: RunContext[Workspace], out: Assembled) -> Assembled:
            src = host_path(ctx.deps, out.fcstd)
            if not src.is_file():
                raise ModelRetry(f"{out.fcstd} does not exist. Call build('gripper'), then answer with its result.")
            boxes = gripper_boxes(ctx.deps.kdb)
            measured = solid.measure(src.with_suffix(".stl")) if src.with_suffix(".stl").is_file() else None
            if measured is not None and abs(measured.volume - sum(boxes.values())) > VOLUME_TOLERANCE * sum(boxes.values()):
                raise ModelRetry(f"the gripper mesh holds {measured.volume:.0f} mm^3, but its four boxes in the kDB "
                                 f"hold {sum(boxes.values()):.0f}. Call build('gripper') again.")
            dest = ctx.deps.repo / "cad" / "gripper"
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest / "gripper.FCStd")
            if src.with_suffix(".stl").is_file():
                shutil.copyfile(src.with_suffix(".stl"), dest / "gripper.stl")
            return out
    else:
        @agent.output_validator
        def assembly_saved(ctx: RunContext[Workspace], out: Assembled) -> Assembled:
            src = host_path(ctx.deps, out.fcstd)
            if not src.is_file():
                raise ModelRetry(f"{out.fcstd} does not exist. Call build('assembly'), then answer with its result.")
            (ctx.deps.repo / "cad").mkdir(exist_ok=True)
            shutil.copyfile(src, ctx.deps.repo / "cad" / "ar4.FCStd")
            return out

    return agent


def mismatches(m: solid.Measure, part: Part) -> list[str]:
    """What differs between the measured mesh and the part the agent expected."""
    if not m.closed:
        return ["the mesh is not closed, so it is not a solid"]
    out = []
    if m.pieces != 1:
        out.append(f"the mesh is {m.pieces} separate pieces, not one")
    if abs(m.volume - part.expected_volume_mm3) > VOLUME_TOLERANCE * max(part.expected_volume_mm3, 1.0):
        out.append(f"its volume is {m.volume:.1f} mm^3, not {part.expected_volume_mm3:.1f}")
    got, want = sorted(m.size), sorted(part.expected_size_mm)
    if any(abs(g - w) > SIZE_TOLERANCE for g, w in zip(got, want)):
        out.append(f"its bounding box is {' x '.join(f'{v:.1f}' for v in m.size)} mm, not "
                   f"{' x '.join(f'{v:.1f}' for v in part.expected_size_mm)}")
    if m.through_holes is not None and m.through_holes != part.expected_through_holes:
        out.append(f"it has {m.through_holes} through holes, not {part.expected_through_holes}")
    return out


def gripper_boxes(kdb: Path) -> dict[str, float]:
    """Each gripper box's volume in mm^3, from the kDB: the base, the carriage and the two jaws."""
    v = {alias: value for alias, _, value in cadscript.gripper_rows(kdb)}
    jaw = v["jaw_thickness"] * v["jaw_width"] * v["jaw_length"]
    return {"base": v["base_length"] * v["base_width"] * v["base_height"],
            "carriage": v["carriage_length"] * v["carriage_width"] * v["carriage_height"], "jaw1": jaw, "jaw2": jaw}


def build_part(agent: Agent, repo: Path, kdb: Path, link: str):
    if link.strip().lower() == "gripper":
        return agent.run_sync("Build the gripper: call build('gripper').", deps=Workspace(repo, kdb)).output
    if link.strip().lower() == "assembly":
        return agent.run_sync("Build the assembly: call build('assembly').", deps=Workspace(repo, kdb)).output
    return agent.run_sync(f"Build the link described on {link}: call build({link!r}).", deps=Workspace(repo, kdb)).output

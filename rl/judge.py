"""The plan executor and the judge: run the PDDL plan with the two skills, then decide every episode from the log.

    python -m rl.judge skills/pick.pt skills/place.pt                  # 512 episodes from PRACTICE_SEED
    python -m rl.judge skills/pick.pt skills/place.pt --name practice  # the page's name under kdb/evaluations/

The executor takes its plan from rl/domain.pddl and rl/problem.pddl (pick, then place). It starts an action in a
world only while the action's precondition holds there, checked with rl.predicates on the world's state, and
refuses it otherwise. An action ends when its goal has held for HOLD_S, or fails after ACTION_TIMEOUT_S, when the
cube goes beyond 1 m of the base, or when the world turns non-finite. Every control step, the state the predicates
read (the cube, the box and both jaws) is logged.

The judge never reads the executor's claims. It decides each episode again from the logged state alone, with the
same predicates and the same rules, and writes the result: an Evaluation page under kdb/evaluations/, one row per
episode in evaluations/<name>-episodes.csv, and the logged trace in evaluations/<name>-trace.npz. It also counts
the episodes where its verdict and the executor's claim differ, which should be none.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
from collections import Counter
from pathlib import Path

import numpy as np
import torch

from twin_tools import task as T
from twin_tools.skill import load_skill

from . import predicates as P
from .env import CONTROL_DT, HOLD_STEPS, LOST, PICK, PLACE, REPO, PickPlaceEnv
from .plan import plan

ACTION_STEPS = int(round(T.ACTION_TIMEOUT_S / CONTROL_DT))  # 250 control steps per action
FAILURES = ("timed out", "cube beyond 1 m", "not finite", "precondition false")


def preconditions(env: PickPlaceEnv, cube: torch.Tensor, jaws, speed: torch.Tensor) -> dict[str, torch.Tensor]:
    """Each action's PDDL precondition in every world: pick needs (on cube) and (gripper-empty); place needs
    (holding cube)."""
    return {"pick": P.on(cube, speed) & P.gripper_empty(jaws, cube), "place": P.holding(jaws, cube)}


def execute(pick: Path, place: Path, episodes: int, seed: int, kdb: Path, device: str | None = None):
    """Run the plan in episodes worlds. Returns the log (what the predicates read, every step), the start
    placements, and the executor's claim per world: (stage, outcome)."""
    steps = [s[0] for s in plan()]
    if steps != ["pick", "place"]:
        raise ValueError(f"the plan is {steps}; this executor runs pick, then place")
    env = PickPlaceEnv("pick", num_envs=episodes, device=device, seed=seed, kdb=kdb, auto_reset=False)
    skills = {PICK: load_skill(pick, device=env.device), PLACE: load_skill(place, device=env.device)}
    n, dev = episodes, env.device

    o = env.observe()
    jaws = o["jaws"]
    start = {"cube": o["cube"].clone().cpu(), "box": o["box"].clone().cpu()}
    stage = torch.zeros(n, dtype=torch.long, device=dev)  # 0 pick, 1 place, 2 finished
    in_action = torch.zeros(n, dtype=torch.long, device=dev)
    streak = torch.zeros(n, dtype=torch.long, device=dev)
    claims: list[tuple[str, str] | None] = [None] * n

    ok = preconditions(env, o["cube"], jaws, torch.zeros(n, device=dev))["pick"]
    for i in torch.nonzero(~ok).squeeze(-1).tolist():
        claims[i] = ("pick", "precondition false")
        stage[i] = 2

    log = {"cube": [o["cube"].cpu()], "box": [o["box"].cpu()], "jaw0": [jaws[0][0].cpu()], "jaw1": [jaws[1][0].cpu()]}
    obs = env.get_observations()["policy"]
    prev = o["cube"][:, :3].clone()
    for _ in range(2 * ACTION_STEPS + 2):
        a = torch.where((stage == 0).unsqueeze(-1), skills[PICK](obs), skills[PLACE](obs))
        a = torch.where((stage == 2).unsqueeze(-1), torch.zeros_like(a), a)
        obs, _, _, _ = env.step(a)
        obs = obs["policy"]
        o = env.observe()
        cube, jaws = o["cube"], o["jaws"]
        for k, v in (("cube", cube), ("box", o["box"]), ("jaw0", jaws[0][0]), ("jaw1", jaws[1][0])):
            log[k].append(v.cpu())
        speed = (cube[:, :3] - prev).norm(dim=-1) / CONTROL_DT
        prev = cube[:, :3].clone()

        running = stage < 2
        in_action = torch.where(running, in_action + 1, in_action)
        goal = torch.where(stage == 0, P.holding(jaws, cube), P.inside(cube, o["box"], speed) & P.gripper_empty(jaws, cube))
        streak = torch.where(running & goal, streak + 1, torch.zeros_like(streak))
        finite = torch.isfinite(cube).all(-1)
        lost = cube[:, :3].norm(dim=-1) > LOST
        reached = running & (streak >= HOLD_STEPS)
        failed = running & ~reached & (~finite | lost | (in_action >= ACTION_STEPS))

        for i in torch.nonzero(failed).squeeze(-1).tolist():
            why = "not finite" if not bool(finite[i]) else "cube beyond 1 m" if bool(lost[i]) else "timed out"
            claims[i] = (steps[int(stage[i])], why)
            stage[i] = 2
        done_place = reached & (stage == 1)
        for i in torch.nonzero(done_place).squeeze(-1).tolist():
            claims[i] = ("place", "success")
            stage[i] = 2
        handed = reached & (stage == 0)
        if handed.any():
            ready = preconditions(env, cube, jaws, speed)["place"]
            for i in torch.nonzero(handed & ~ready).squeeze(-1).tolist():
                claims[i] = ("place", "precondition false")
                stage[i] = 2
            go = handed & ready
            env.handover(go)
            stage = torch.where(go, torch.ones_like(stage), stage)
            in_action = torch.where(go, torch.zeros_like(in_action), in_action)
            streak = torch.where(go, torch.zeros_like(streak), streak)
        if bool((stage == 2).all()):
            break
    for i, c in enumerate(claims):
        if c is None:
            claims[i] = (steps[min(int(stage[i]), 1)], "timed out")
    return {k: torch.stack(v, 1) for k, v in log.items()}, start, claims, [j for _, j in env.observe()["jaws"]]


def judge(log: dict[str, torch.Tensor], jaw_shapes) -> list[dict]:
    """Each episode's verdict from the logged state alone: pick must hold the cube for HOLD_S within its
    ACTION_TIMEOUT_S; place, starting the step after, must leave the cube inside the box with the gripper empty for
    HOLD_S within its own. The cube beyond 1 m of the base, or a non-finite state, fails the episode at once."""
    cube, box = log["cube"], log["box"]
    n, steps = cube.shape[0], cube.shape[1]
    jaws_at = lambda t: [(log["jaw0"][:, t], jaw_shapes[0]), (log["jaw1"][:, t], jaw_shapes[1])]
    verdicts = [None] * n
    phase = torch.zeros(n, dtype=torch.long)
    since = torch.zeros(n, dtype=torch.long)
    streak = torch.zeros(n, dtype=torch.long)
    pick_step = torch.full((n,), -1, dtype=torch.long)
    done = torch.zeros(n, dtype=torch.bool)
    for t in range(1, steps):
        c = cube[:, t]
        speed = (c[:, :3] - cube[:, t - 1, :3]).norm(dim=-1) / CONTROL_DT
        jaws = jaws_at(t)
        since = torch.where(done, since, since + 1)
        goal = torch.where(phase == 0, P.holding(jaws, c), P.inside(c, box[:, t], speed) & P.gripper_empty(jaws, c))
        streak = torch.where(~done & goal, streak + 1, torch.zeros_like(streak))
        finite = torch.isfinite(c).all(-1)
        lost = c[:, :3].norm(dim=-1) > LOST
        reached = ~done & (streak >= HOLD_STEPS)
        failed = ~done & ~reached & (~finite | lost | (since >= ACTION_STEPS))
        for i in torch.nonzero(failed).squeeze(-1).tolist():
            why = "not finite" if not bool(finite[i]) else "cube beyond 1 m" if bool(lost[i]) else "timed out"
            verdicts[i] = {"verdict": False, "stage": "pick" if int(phase[i]) == 0 else "place", "failure": why}
            done[i] = True
        for i in torch.nonzero(reached & (phase == 1)).squeeze(-1).tolist():
            verdicts[i] = {"verdict": True, "stage": "place", "failure": ""}
            done[i] = True
        picked = reached & (phase == 0)
        pick_step = torch.where(picked, torch.full_like(pick_step, t), pick_step)
        phase = torch.where(picked, torch.ones_like(phase), phase)
        since = torch.where(picked, torch.zeros_like(since), since)
        streak = torch.where(picked, torch.zeros_like(streak), streak)
        if bool(done.all()):
            break
    for i in range(n):
        if verdicts[i] is None:  # the log ended first: the executor stopped this world, so it ran out of time
            verdicts[i] = {"verdict": False, "stage": "pick" if int(phase[i]) == 0 else "place", "failure": "timed out"}
        verdicts[i]["picked"] = bool(pick_step[i] >= 0)
        verdicts[i]["pick_step"] = int(pick_step[i])
    return verdicts


def yaw(q: torch.Tensor) -> torch.Tensor:
    return torch.atan2(2 * (q[:, 3] * q[:, 2] + q[:, 0] * q[:, 1]), 1 - 2 * (q[:, 1] ** 2 + q[:, 2] ** 2))


def write(name: str, kdb: Path, out: Path, seed: int, pick: Path, place: Path, log, start, claims, verdicts) -> dict:
    """The Evaluation page, the episode table and the trace."""
    n = len(verdicts)
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    out.mkdir(parents=True, exist_ok=True)
    table = out / f"{name}-episodes.csv"
    trace = out / f"{name}-trace.npz"
    cube0, box0 = start["cube"], start["box"]
    with table.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["episode", "cube_x", "cube_y", "cube_yaw", "box_x", "box_y", "verdict", "stage", "failure",
                    "picked", "pick_step", "executor_stage", "executor_outcome"])
        for i, (v, c) in enumerate(zip(verdicts, claims)):
            w.writerow([i, f"{float(cube0[i, 0]):.5f}", f"{float(cube0[i, 1]):.5f}", f"{float(yaw(cube0[i:i + 1, 3:7])[0]):.5f}",
                        f"{float(box0[i, 0]):.5f}", f"{float(box0[i, 1]):.5f}", int(v["verdict"]), v["stage"],
                        v["failure"], int(v["picked"]), v["pick_step"], c[0], c[1]])
    np.savez_compressed(trace, **{k: v.numpy().astype(np.float16) for k, v in log.items()})

    successes = sum(v["verdict"] for v in verdicts)
    picked = sum(v["picked"] for v in verdicts)
    kinds = Counter(f"{v['stage']}: {v['failure']}" for v in verdicts if not v["verdict"])
    disagree = sum((c == ("place", "success")) != v["verdict"] for v, c in zip(verdicts, claims))
    rate = successes / n
    page_rel = f"evaluations/{name}.md"
    worst = kinds.most_common(1)[0] if kinds else None
    explanation = (f"The arm put the cube in the box with the gripper empty in {successes} of {n} episodes "
                   f"({rate:.1%}) drawn from seed {seed}. Pick held the cube in {picked} episodes ({picked / n:.1%}); "
                   + (f"the most common failure was {worst[0]} ({worst[1]} episodes). " if worst else "no episode failed. ")
                   + f"The judge decided every episode from the logged state; its verdict and the executor's claim "
                   f"differ in {disagree} episodes.")
    fm = {
        "type": "Evaluation",
        "title": f"Evaluation {name}: pick then place, seed {seed}",
        "generated": {"by": "rl/judge.py", "at": now.isoformat().replace("+00:00", "Z")},
        "seed": seed,
        "episodes": n,
        "success_rate": round(rate, 6),
        "pick_success": round(picked / n, 6),
        "failures": {k: round(c / n, 6) for k, c in sorted(kinds.items())},
        "judged_by": "rl/judge.py",
        "weights": [str(pick), str(place)],
        "trace": [f"../../{out.name}/{trace.name}", f"../../{out.name}/{table.name}"],
        "executor_disagreements": disagree,
        "explanation": explanation,
    }
    import yaml

    page = kdb / page_rel
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text("---\n" + yaml.safe_dump(fm, sort_keys=False, allow_unicode=True) + "---\n\n"
                    f"# {fm['title']}\n", encoding="utf-8")
    add_to_index(kdb, fm["title"], page_rel)
    add_to_log(kdb, now.date().isoformat(), f"- judge: wrote [{fm['title']}]({page_rel}): success rate {rate:.3f} over {n} episodes.")
    return fm


def add_to_index(kdb: Path, title: str, rel: str) -> None:
    path = kdb / "index.md"
    text = path.read_text(encoding="utf-8")
    if f"]({rel})" in text:
        text = re.sub(rf"- \[[^\]]*\]\({re.escape(rel)}\)", f"- [{title}]({rel})", text)
    elif "## Evaluations" in text:
        text = text.replace("## Evaluations\n\n", f"## Evaluations\n\n- [{title}]({rel})\n", 1)
    else:
        text = text.rstrip("\n") + f"\n\n## Evaluations\n\n- [{title}]({rel})\n"
    path.write_text(text, encoding="utf-8")


def add_to_log(kdb: Path, today: str, entry: str) -> None:
    """The same layout the ingest writes: one ## YYYY-MM-DD heading per day, newest first."""
    path = kdb / "log.md"
    text = path.read_text(encoding="utf-8") if path.is_file() else "# Log\n\nOne entry per ingest, newest first.\n"
    first = re.search(r"^## .*$", text, re.MULTILINE)
    if first and first.group(0).strip() == f"## {today}":
        text = text[:first.end()] + f"\n\n{entry}" + text[first.end():]
    else:
        at = first.start() if first else len(text)
        text = text[:at].rstrip("\n") + "\n\n" + f"## {today}\n\n{entry}\n\n" + text[at:].lstrip("\n")
    path.write_text(text.rstrip("\n") + "\n", encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pick", type=Path)
    ap.add_argument("place", type=Path)
    ap.add_argument("--episodes", type=int, default=T.EVAL_EPISODES)
    ap.add_argument("--seed", type=int, default=T.PRACTICE_SEED)
    ap.add_argument("--name", default=None, help="the page's name under kdb/evaluations/ (default: practice-<seed>)")
    ap.add_argument("--kdb", type=Path, default=REPO / "kdb")
    ap.add_argument("--out", type=Path, default=REPO / "evaluations", help="where the episode table and trace go")
    ap.add_argument("--device", default=None)
    args = ap.parse_args(argv)
    name = args.name or f"practice-{args.seed}"

    log, start, claims, jaw_shapes = execute(args.pick, args.place, args.episodes, args.seed, args.kdb, args.device)
    verdicts = judge(log, jaw_shapes)
    fm = write(name, args.kdb, args.out, args.seed, args.pick, args.place, log, start, claims, verdicts)
    print(json.dumps({k: fm[k] for k in ("success_rate", "pick_success", "failures", "executor_disagreements")}, indent=1))
    print(f"wrote {args.kdb / 'evaluations' / (name + '.md')}, {args.out / (name + '-episodes.csv')}, "
          f"{args.out / (name + '-trace.npz')}")


if __name__ == "__main__":
    main()

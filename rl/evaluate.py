"""Export, check, screen and evaluate skills the way the course does.

    python -m rl.evaluate export runs/pick-s0/model_300.pt pick skills/pick.pt    # TorchScript + check_skill
    python -m rl.evaluate skill pick skills/pick.pt --episodes 512                # one skill on fresh episodes
    python -m rl.evaluate screen pick runs/pick-s0 --episodes 128                 # every checkpoint, best first
    python -m rl.evaluate chain skills/pick.pt skills/place.pt --episodes 512     # pick then place, as graded

Evaluation draws its episodes from PRACTICE_SEED; screening uses SCREEN_SEED, so that choosing a checkpoint does
not tune it to the practice worlds. Neither seed is ever trained on. A skill acts on raw observations through
twin_tools.skill.load_skill, the way the course runs it, and every episode is decided by rl.predicates, never by a
skill's own signal.
"""

from __future__ import annotations

import argparse
import glob
import re
import tempfile
from collections import Counter
from pathlib import Path

import torch

from twin_tools.skill import check_skill, load_skill
from twin_tools.task import EVAL_EPISODES, PRACTICE_SEED

from .env import PICK, PLACE, REPO, PickPlaceEnv
from .train import config

SCREEN_SEED = 40_000
OUTCOMES = {1: "success", 2: "timed out", 3: "cube beyond 1 m", 4: "non-finite world"}


def export(checkpoint: Path, skill: str, out: Path, kdb: Path) -> list[str]:
    """Write the checkpoint's policy, its observation normalizer inside, as TorchScript, and check it."""
    from rsl_rl.runners import OnPolicyRunner

    env = PickPlaceEnv(skill, num_envs=2, device="cpu", seed=1, kdb=kdb)
    runner = OnPolicyRunner(env, config(1, 0), log_dir=None, device="cpu")
    runner.load(str(checkpoint), map_location="cpu")
    out.parent.mkdir(parents=True, exist_ok=True)
    runner.export_policy_to_jit(str(out.parent), filename=out.name)
    return check_skill(out)


def run_skill(path: Path, skill: str, episodes: int, seed: int, kdb: Path, device: str | None = None) -> Counter:
    """One fresh episode in each of episodes worlds; the count of each outcome."""
    env = PickPlaceEnv(skill, num_envs=episodes, device=device, seed=seed, kdb=kdb, auto_reset=False)
    act = load_skill(path, device=env.device)
    obs = env.get_observations()["policy"]
    for _ in range(env.max_episode_length + 1):
        obs, _, _, _ = env.step(act(obs))
        obs = obs["policy"]
        if env.finished.all():
            break
    return Counter(OUTCOMES.get(int(o), "running") for o in env.outcome)


def chain(pick: Path, place: Path, episodes: int, seed: int, kdb: Path, device: str | None = None) -> Counter:
    """pick until the cube has been held for HOLD_S, then place at once, each with its own time, as graded."""
    env = PickPlaceEnv("pick", num_envs=episodes, device=device, seed=seed, kdb=kdb, auto_reset=False)
    acts = {PICK: load_skill(pick, device=env.device), PLACE: load_skill(place, device=env.device)}
    result = ["running"] * episodes
    obs = env.get_observations()["policy"]
    for _ in range(2 * env.max_episode_length + 2):
        a = torch.where((env.phase == PICK).unsqueeze(-1), acts[PICK](obs), acts[PLACE](obs))
        obs, _, done, _ = env.step(a)
        obs = obs["policy"]
        handed = done & (env.phase == PICK) & (env.outcome == 1)
        for i in torch.nonzero(done & ~handed).squeeze(-1).tolist():
            stage = "pick" if int(env.phase[i]) == PICK else "place"
            result[i] = "success" if stage == "place" and int(env.outcome[i]) == 1 else f"{stage}: {OUTCOMES[int(env.outcome[i])]}"
        if handed.any():
            env.handover(handed)
        if all(r != "running" for r in result):
            break
    return Counter(result)


def report(counts: Counter, title: str) -> float:
    total = sum(counts.values())
    rate = counts.get("success", 0) / total
    print(f"{title}: {rate:.3f} success over {total} episodes")
    for k, v in counts.most_common():
        print(f"  {k:<28} {v:>5}  {v / total:.3f}")
    return rate


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("checkpoint", type=Path)
    e.add_argument("skill", choices=["pick", "place"])
    e.add_argument("out", type=Path)
    s = sub.add_parser("skill")
    s.add_argument("skill", choices=["pick", "place"])
    s.add_argument("path", type=Path)
    sc = sub.add_parser("screen")
    sc.add_argument("skill", choices=["pick", "place"])
    sc.add_argument("log", type=Path)
    c = sub.add_parser("chain")
    c.add_argument("pick", type=Path)
    c.add_argument("place", type=Path)
    for p in (s, sc, c):
        p.add_argument("--episodes", type=int, default=EVAL_EPISODES)
        p.add_argument("--seed", type=int, default=None)
        p.add_argument("--device", default=None)
    for p in (e, s, sc, c):
        p.add_argument("--kdb", type=Path, default=REPO / "kdb")
    args = ap.parse_args(argv)

    if args.cmd == "export":
        problems = export(args.checkpoint, args.skill, args.out, args.kdb)
        print(f"wrote {args.out}; check_skill: {problems or 'fits the interface'}")
    elif args.cmd == "skill":
        report(run_skill(args.path, args.skill, args.episodes, args.seed or PRACTICE_SEED, args.kdb, args.device),
               f"{args.skill} {args.path}")
    elif args.cmd == "chain":
        report(chain(args.pick, args.place, args.episodes, args.seed or PRACTICE_SEED, args.kdb, args.device),
               "chain pick -> place")
    else:
        found = sorted(glob.glob(str(args.log / "model_*.pt")), key=lambda p: int(re.search(r"model_(\d+)", p).group(1)))
        scores = []
        with tempfile.TemporaryDirectory() as tmp:
            for ckpt in found:
                out = Path(tmp) / "skill.pt"
                export(Path(ckpt), args.skill, out, args.kdb)
                rate = report(run_skill(out, args.skill, args.episodes, args.seed or SCREEN_SEED, args.kdb, args.device),
                              Path(ckpt).name)
                scores.append((rate, ckpt))
        print("\nbest checkpoints:")
        for rate, ckpt in sorted(scores, reverse=True)[:5]:
            print(f"  {rate:.3f}  {ckpt}")


if __name__ == "__main__":
    main()

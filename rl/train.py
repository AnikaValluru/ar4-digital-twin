"""Train a skill with PPO from rsl_rl, on the configuration of the pipeline guide.

    python -m rl.train pick --seed 0 --log runs/pick-s0                    # 400 iterations, 4096 worlds
    python -m rl.train pick --seed 0 --log runs/pick-s0 --resume           # carry on from the newest checkpoint
    python -m rl.train place --seed 0 --log runs/place-s0

A checkpoint is saved every 50 iterations as <log>/model_<iteration>.pt. Never train on twin_tools.task's
PRACTICE_SEED: the evaluation draws from it, and training on it makes the estimate too high.
"""

from __future__ import annotations

import argparse
import glob
import os
import re
from pathlib import Path

import torch

from twin_tools.task import PRACTICE_SEED

from .env import REPO, PickPlaceEnv


def config(iterations: int, seed: int) -> dict:
    """The OnPolicyRunner configuration of Isaac Lab's Franka lift task, with observation normalization on."""
    mlp = dict(hidden_dims=[256, 128, 64], activation="elu", obs_normalization=True)
    return {
        "seed": seed,
        "num_steps_per_env": 24,
        "max_iterations": iterations,
        "save_interval": 50,
        "obs_groups": {"actor": ["policy"], "critic": ["policy"]},
        "check_for_nan": True,
        "logger": "tensorboard",
        "algorithm": dict(class_name="PPO", value_loss_coef=1.0, use_clipped_value_loss=True, clip_param=0.2,
                          entropy_coef=0.006, num_learning_epochs=5, num_mini_batches=4, learning_rate=1e-4,
                          schedule="adaptive", gamma=0.98, lam=0.95, desired_kl=0.01, max_grad_norm=1.0),
        "actor": dict(class_name="MLPModel", **mlp,
                      distribution_cfg=dict(class_name="GaussianDistribution", init_std=1.0)),
        "critic": dict(class_name="MLPModel", **mlp),
    }


def newest(log: Path) -> Path | None:
    found = sorted(glob.glob(str(log / "model_*.pt")), key=lambda p: int(re.search(r"model_(\d+)", p).group(1)))
    return Path(found[-1]) if found else None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("skill", choices=["pick", "place"])
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--iterations", type=int, default=400, help="the run's total iterations; --resume runs the rest")
    ap.add_argument("--worlds", type=int, default=4096)
    ap.add_argument("--log", type=Path, required=True, help="where checkpoints and TensorBoard logs go")
    ap.add_argument("--resume", action="store_true", help="carry on from the newest checkpoint in --log")
    ap.add_argument("--kdb", type=Path, default=REPO / "kdb")
    ap.add_argument("--device", default=None)
    ap.add_argument("--pick-skill", type=Path, default=None,
                    help="place only: start half its resets from where this pick skill hands over")
    args = ap.parse_args(argv)
    if args.seed == PRACTICE_SEED:
        raise SystemExit(f"seed {PRACTICE_SEED} is PRACTICE_SEED, which the evaluation uses; pick another")

    from rsl_rl.runners import OnPolicyRunner

    torch.manual_seed(args.seed)
    env = PickPlaceEnv(args.skill, num_envs=args.worlds, device=args.device, seed=args.seed, kdb=args.kdb,
                       pick_skill=args.pick_skill)
    args.log.mkdir(parents=True, exist_ok=True)
    runner = OnPolicyRunner(env, config(args.iterations, args.seed), log_dir=str(args.log), device=env.device)
    if args.resume and (ckpt := newest(args.log)) is not None:
        print(f"resuming from {ckpt}")
        runner.load(str(ckpt))
    left = args.iterations - runner.current_learning_iteration
    if left <= 0:
        print(f"{args.log} already has {runner.current_learning_iteration} iterations")
        return
    runner.learn(num_learning_iterations=left, init_at_random_ep_len=True)
    final = args.log / f"model_{runner.current_learning_iteration}.pt"
    runner.save(str(final))
    print(f"saved {final}")


if __name__ == "__main__":
    main()

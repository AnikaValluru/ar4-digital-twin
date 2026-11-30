"""The pick-and-place environment: an rsl_rl VecEnv over many copies of one world, built on the twin.

One world is the twin from twin/build.py, the table (a ground plane at TABLE_Z), the course cube and the course box.
ModelBuilder.replicate copies it, and every world steps together, one control step (50 Hz, 20 solver steps of
1 ms) at a time, with the settings of the pipeline guide: SolverMuJoCo with an elliptic cone and impratio 10,
contacts of time constant 2 ms and friction CUBE_FRICTION on the jaws, the cube, the box and the table, a 5 mm
contact gap on those shapes, the twin's own contacts filtered, position drives at the guide's gains, and the jaw
target ramped at every solver step.

Each world runs one skill, its phase: 0 is pick and 1 is place. Training sets every world to one skill; the chained
evaluation hands a world from pick to place when pick succeeds. Every world resets into its skill's precondition:

pick   the grasp frame pointing down 0.20 m above (0.30, 0), each arm joint moved by up to 0.1 rad, the jaws open,
       the cube and the box drawn with sample_placements.
place  a holding state: the cube drawn as pick's is (x, y and yaw), the grasp frame pointing down at the cube's
       centre, from the floor height up to 0.20 m, the jaws facing a pair of cube faces (IK solved for every reset
       world at once). The jaws start open and close on the cube over the first 10 control steps while the cube is
       held still (gravity off for it), then the cube is let go for 10 more with the arm held; those 20 steps
       ignore the policy and give zero reward.

The observations and actions are twin_tools.skill's, and the predicates are rl.predicates'.
"""

from __future__ import annotations

import importlib.util
import math
import os
import sys
from pathlib import Path

import numpy as np
import torch
import warp as wp
from tensordict import TensorDict

import newton
from twin_tools import kdb as K
from twin_tools import skill as S
from twin_tools import task as T

from . import kin
from . import predicates as P

REPO = Path(__file__).resolve().parent.parent

DT = 1e-3                    # s, solver step
SUBSTEPS = 20                # solver steps per control step
CONTROL_DT = SUBSTEPS * DT   # 0.02 s, CONTROL_HZ = 50
EPISODE_S = T.ACTION_TIMEOUT_S
HOLD_STEPS = int(round(T.HOLD_S / CONTROL_DT))   # 25
SETTLE_PIN, SETTLE_HOLD = 10, 10                 # place's settle: steps with the cube held, then with it free
CONTACT_TIMECONST, CONTACT_DAMPRATIO = 2e-3, 1.0
CONTACT_GAP = 0.005          # m
ARM_SATURATE = 0.05          # rad: an arm drive reaches its effort limit this far from its target
JAW_SATURATE = 1e-3          # m
HOME = (0.30, 0.0, 0.20)     # m, pick's grasp-frame start
PICK_NOISE = 0.1             # rad
PLACE_NOISE = 0.02           # rad, spread around the IK pose; the cube follows the grasp frame
PLACE_FLOOR = T.CUBE_EDGE / 2 + 0.022  # m: the grasp frame's lowest start, cube bottom 22 mm up
PICK_END_FRAC = 0.5          # share of place resets that start from where the pick skill handed over
PLACE_TOP = 0.20
LOST = 1.0                   # m from the base
ARM = [f"J{n}" for n in range(1, 7)]
JAWS = ["JAW1", "JAW2"]

PICK, PLACE = 0, 1

# reward weights, from the guide's table
W_PICK = dict(reaching=1.0, lifted=15.0, holding=20.0, action_rate=-1e-4, joint_vel=-1e-4)
W_PLACE = dict(tracking_coarse=16.0, tracking_fine=5.0, release=10.0, placed=20.0, action_rate=-1e-4, joint_vel=-1e-4)


@wp.kernel
def _ramp(target: wp.array(dtype=wp.float32), goal: wp.array(dtype=wp.float32), jaws: wp.array(dtype=wp.int32),
          coords: int, rate: float):
    """Move each jaw target toward its world's goal by at most rate: the ramp, run at every solver step."""
    tid = wp.tid()
    w = tid // 2
    i = w * coords + jaws[tid % 2]
    target[i] = target[i] + wp.clamp(goal[w] - target[i], -rate, rate)


@wp.kernel
def _pin(q: wp.array(dtype=wp.float32), qd: wp.array(dtype=wp.float32), pose: wp.array2d(dtype=wp.float32),
         mask: wp.array(dtype=wp.int32), coords: int, dofs: int, q0: int, qd0: int):
    """Hold the cube still in the worlds whose mask is set: place's settle, gravity off for the cube."""
    w = wp.tid()
    if mask[w] != 0:
        for k in range(7):
            q[w * coords + q0 + k] = pose[w, k]
        for k in range(6):
            qd[w * dofs + qd0 + k] = 0.0


def load_twin(build: Path):
    spec = importlib.util.spec_from_file_location("ar4_twin_build", build)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ar4_twin_build"] = mod
    spec.loader.exec_module(mod)
    return mod


def matrix(t) -> np.ndarray:
    """A Warp transform as a 4x4 matrix."""
    p, q = np.array(t[:3], dtype=float), np.array(t[3:7], dtype=float)
    x, y, z, w = q
    R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    M = np.eye(4)
    M[:3, :3], M[:3, 3] = R, p
    return M


def yaw_quat(yaw: torch.Tensor) -> torch.Tensor:
    z = torch.zeros_like(yaw)
    return torch.stack([z, z, torch.sin(yaw / 2), torch.cos(yaw / 2)], -1)


class PickPlaceEnv:
    """rsl_rl's VecEnv interface (get_observations, step, num_envs, num_actions, max_episode_length,
    episode_length_buf, device, cfg) over world_count worlds running skill ("pick" or "place")."""

    def __init__(self, skill: str = "pick", num_envs: int = 4096, device: str | None = None, seed: int = 0,
                 build: Path = REPO / "twin" / "build.py", kdb: Path = REPO / "kdb", auto_reset: bool = True,
                 pick_skill: Path | None = None):
        self.skill = skill
        self.num_envs = num_envs
        self.num_actions = S.ACT_DIM
        self.device = device or ("cuda:0" if torch.cuda.is_available() else "cpu")
        self.auto_reset = auto_reset
        self.cfg = {"skill": skill, "num_envs": num_envs, "seed": seed}
        self.rng = np.random.default_rng(seed)
        self.gen = torch.Generator(device="cpu").manual_seed(seed)
        K.use(kdb)
        self.twin = load_twin(Path(build))
        self._build_model()
        self._index()
        self._buffers()
        self.reset_all()
        self.end_q = None
        if skill == "place" and pick_skill is not None:
            self._pick_end_bank(Path(pick_skill))
            self.reset_all()

    # ---------------------------------------------------------------- model

    def _contact(self) -> dict:
        return dict(mu=T.CUBE_FRICTION, ke=1.0 / (CONTACT_TIMECONST * CONTACT_DAMPRATIO) ** 2,
                    kd=2.0 / CONTACT_TIMECONST, gap=CONTACT_GAP)

    def _build_model(self):
        c = self._contact()
        w = newton.ModelBuilder()
        self.twin.build(w)
        # the twin: its drives at the guide's gains, its colliding shapes with the harness contact, filtered pairwise
        for j, label in enumerate(w.joint_label):
            if label in ARM or label in JAWS:
                d = w.joint_qd_start[j]
                effort, vel = w.joint_effort_limit[d], w.joint_velocity_limit[d]
                w.joint_target_mode[d] = int(newton.JointTargetMode.POSITION)
                w.joint_target_ke[d] = effort / (ARM_SATURATE if label in ARM else JAW_SATURATE)
                w.joint_target_kd[d] = effort / vel
        twin_shapes = [i for i in range(w.shape_count) if w.shape_flags[i] & int(newton.ShapeFlags.COLLIDE_SHAPES)]
        for i in twin_shapes:
            w.shape_material_mu[i], w.shape_material_ke[i], w.shape_material_kd[i] = c["mu"], c["ke"], c["kd"]
            if hasattr(w, "shape_gap"):
                w.shape_gap[i] = c["gap"]
        for a in range(len(twin_shapes)):
            for b in range(a + 1, len(twin_shapes)):
                w.add_shape_collision_filter_pair(twin_shapes[a], twin_shapes[b])
        cfg = lambda density: newton.ModelBuilder.ShapeConfig(density=density, **c)
        w.add_ground_plane(cfg=cfg(0.0))
        h = T.CUBE_EDGE / 2
        self.cube_body = w.add_body(xform=wp.transform((0.3, 0.0, h), wp.quat_identity()), label="cube")
        w.add_shape_box(self.cube_body, hx=h, hy=h, hz=h, cfg=cfg(T.CUBE_MASS / T.CUBE_EDGE**3), label="cube")
        # the box: a bottom plate and four walls, its frame at the centre of its bottom face
        t, H, inner = T.BOX_WALL_THICKNESS, T.BOX_WALL_HEIGHT, T.BOX_INNER
        outer = inner / 2 + t
        parts = [((0.0, 0.0, t / 2), (outer, outer, t / 2))]
        for sx, sy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            centre = (sx * (inner / 2 + t / 2), sy * (inner / 2 + t / 2), H / 2)
            half = (t / 2, outer, H / 2) if sx else (outer, t / 2, H / 2)
            parts.append((centre, half))
        volume = sum(8 * hx * hy * hz for _, (hx, hy, hz) in parts)
        self.box_body = w.add_body(xform=wp.transform((0.3, 0.2, 0.0), wp.quat_identity()), label="box")
        for i, (centre, (hx, hy, hz)) in enumerate(parts):
            w.add_shape_box(self.box_body, xform=wp.transform(centre, wp.quat_identity()), hx=hx, hy=hy, hz=hz,
                            cfg=cfg(T.BOX_MASS / volume), label=f"box_{i}")
        self.world = w
        main = newton.ModelBuilder()
        main.replicate(w, self.num_envs)
        self.model = main.finalize(device=self.device)
        self.solver = newton.solvers.SolverMuJoCo(self.model, cone="elliptic", impratio=10.0, nconmax=128, njmax=256)
        self.states = [self.model.state(), self.model.state()]
        self.control = self.model.control()
        # the grasp frame on the gripper's base body, from the standalone gripper
        g = newton.ModelBuilder()
        grasp = self.twin.build_gripper(g)
        base = g.body_label.index("gripper_base")
        T_bg = np.linalg.inv(matrix(g.body_q[base])) @ matrix(grasp)
        self.T_bg = torch.tensor(T_bg, dtype=torch.float32, device=self.device)

    def _index(self):
        w, n = self.world, self.num_envs
        self.C, self.D, self.B = w.joint_coord_count, w.joint_dof_count, w.body_count
        label = w.joint_label
        self.q_arm = [w.joint_q_start[label.index(j)] for j in ARM]
        self.qd_arm = [w.joint_qd_start[label.index(j)] for j in ARM]
        self.q_jaw = [w.joint_q_start[label.index(j)] for j in JAWS]
        self.qd_jaw = [w.joint_qd_start[label.index(j)] for j in JAWS]
        cube_joint = next(j for j in range(w.joint_count) if w.joint_child[j] == self.cube_body)
        box_joint = next(j for j in range(w.joint_count) if w.joint_child[j] == self.box_body)
        self.q_cube = w.joint_q_start[cube_joint]
        self.qd_cube = w.joint_qd_start[cube_joint]
        self.q_box = w.joint_q_start[box_joint]
        self.qd_box = w.joint_qd_start[box_joint]
        self.gripper_body = w.body_label.index("gripper_base")
        self.jaw_bodies = [w.body_label.index("jaw1"), w.body_label.index("jaw2")]
        dev = self.device
        lim = lambda arr, idx: torch.tensor([arr[w.joint_qd_start[label.index(j)]] for j in idx], device=dev)
        self.lower, self.upper = lim(w.joint_limit_lower, ARM), lim(w.joint_limit_upper, ARM)
        self.vmax = lim(w.joint_velocity_limit, ARM)
        self.stroke = float(w.joint_limit_upper[self.qd_jaw[0]])
        # each jaw's collision box and closing direction (toward its lower limit, along its axis)
        self.jaws = []
        for jb, jl in zip(self.jaw_bodies, JAWS):
            shape = next(i for i in range(w.shape_count) if w.shape_body[i] == jb
                         and w.shape_flags[i] & int(newton.ShapeFlags.COLLIDE_SHAPES))
            axis = w.joint_axis[w.joint_qd_start[label.index(jl)]]
            self.jaws.append(P.Jaw(tuple(float(v) for v in w.shape_scale[shape]), -float(np.sign(axis[0]))))
        rows = []
        for j in range(1, 7):
            page = f"joints/j{j}.md"
            rows.append((K.si(page, "dh_theta_offset"), K.si(page, "dh_alpha"), K.si(page, "dh_d"), K.si(page, "dh_a")))
        # the grasp frame on link 6 = the gripper base on link 6 (mounted at frame 6) times the grasp offset
        self.arm = kin.Arm(rows, self.T_bg, self.lower, self.upper)
        # articulations per world, for eval_fk's mask
        self.art_per_world = self.model.articulation_count // n

    def _view(self, state):
        n = self.num_envs
        q = wp.to_torch(state.joint_q).view(n, self.C)
        qd = wp.to_torch(state.joint_qd).view(n, self.D)
        body = wp.to_torch(state.body_q).view(n, self.B, 7)
        return q, qd, body

    def _buffers(self):
        n, dev = self.num_envs, self.device
        self.target = wp.to_torch(self.control.joint_target_q).view(n, self.C)
        self.phase = torch.full((n,), PICK if self.skill == "pick" else PLACE, dtype=torch.long, device=dev)
        self.episode_length_buf = torch.zeros(n, dtype=torch.long, device=dev)
        self.max_episode_length = int(round(EPISODE_S / CONTROL_DT)) + (SETTLE_PIN + SETTLE_HOLD if self.skill == "place" else 0)
        self.settle = torch.full((n,), SETTLE_PIN + SETTLE_HOLD, dtype=torch.long, device=dev)
        self.streak = torch.zeros(n, dtype=torch.long, device=dev)
        self.last_action = torch.zeros(n, S.ACT_DIM, device=dev)
        self.arm_target = torch.zeros(n, 6, device=dev)
        self._goal = wp.zeros(n, dtype=wp.float32, device=self.device)
        self._pin_pose = wp.zeros((n, 7), dtype=wp.float32, device=self.device)
        self._pin_mask = wp.zeros(n, dtype=wp.int32, device=self.device)
        self._jaw_idx = wp.array(self.q_jaw, dtype=wp.int32, device=self.device)
        self.jaw_goal = wp.to_torch(self._goal)
        self.pin = wp.to_torch(self._pin_pose)
        self.pin_mask = wp.to_torch(self._pin_mask)
        self._graph = None
        self.prev_cube = torch.zeros(n, 3, device=dev)
        self.finished = torch.zeros(n, dtype=torch.bool, device=dev)
        self.outcome = torch.zeros(n, dtype=torch.long, device=dev)  # 0 running, 1 success, 2 timeout, 3 lost, 4 nonfinite
        self.home_q = self._solve_home()

    def _solve_home(self) -> torch.Tensor:
        g = torch.Generator(device="cpu").manual_seed(1234)
        starts = (self.lower.cpu() + (self.upper.cpu() - self.lower.cpu()) * torch.rand(256, 6, generator=g)).to(self.device)
        starts[0] = 0.0
        target = kin.pointing_down(torch.tensor([HOME], device=self.device).expand(256, 3), torch.zeros(256, device=self.device))
        q, pos, rot = self.arm.ik(target, starts, iterations=150)
        best = int(torch.argmin(pos + 0.05 * rot))
        if pos[best] > 2e-3 or rot[best] > 0.02:
            raise RuntimeError(f"no IK solution for pick's home pose {HOME}: {pos[best]:.4f} m, {rot[best]:.4f} rad off")
        return q[best]

    # ---------------------------------------------------------------- resets

    def reset_all(self):
        self.reset(torch.ones(self.num_envs, dtype=torch.bool, device=self.device))

    def reset(self, mask: torch.Tensor):
        idx = torch.nonzero(mask).squeeze(-1)
        if idx.numel() == 0:
            return
        n = idx.numel()
        cube_xyyaw, box_xy = T.sample_placements(self.rng, n)
        cube_xyyaw = torch.tensor(cube_xyyaw, dtype=torch.float32, device=self.device)
        box_xy = torch.tensor(box_xy, dtype=torch.float32, device=self.device)
        q, qd, body = self._view(self.states[0])
        place = self.phase[idx] == PLACE
        arm_q = self.home_q.expand(n, 6) + PICK_NOISE * (2 * torch.rand(n, 6, generator=self.gen) - 1).to(self.device)
        arm_q = torch.max(torch.min(arm_q, self.upper), self.lower)
        cube = torch.zeros(n, 7, device=self.device)
        cube[:, 0], cube[:, 1], cube[:, 2] = cube_xyyaw[:, 0], cube_xyyaw[:, 1], T.TABLE_Z + T.CUBE_EDGE / 2
        cube[:, 3:] = yaw_quat(cube_xyyaw[:, 2])
        if place.any():
            pi = torch.nonzero(place).squeeze(-1)
            pxyyaw, pbox, pq, pcube = self._place_starts(pi.numel())
            cube_xyyaw[pi], box_xy[pi], arm_q[pi], cube[pi] = pxyyaw, pbox, pq, pcube
        q[idx] = 0.0
        qd[idx] = 0.0
        q[idx[:, None], torch.tensor(self.q_arm, device=self.device)] = arm_q
        for j in self.q_jaw:
            q[idx, j] = self.stroke
        q[idx, self.q_cube:self.q_cube + 7] = cube
        box = torch.zeros(n, 7, device=self.device)
        box[:, 0], box[:, 1], box[:, 2], box[:, 6] = box_xy[:, 0], box_xy[:, 1], T.TABLE_Z, 1.0
        q[idx, self.q_box:self.q_box + 7] = box
        self.target[idx] = q[idx]
        self.arm_target[idx] = arm_q
        self.jaw_goal[idx] = torch.where(place, 0.0, self.stroke).to(self.jaw_goal.dtype)
        self.pin[idx] = cube.to(self.pin.dtype)
        self.settle[idx] = torch.where(place, 0, SETTLE_PIN + SETTLE_HOLD)
        self.streak[idx] = 0
        self.episode_length_buf[idx] = 0
        self.last_action[idx] = 0.0
        self.prev_cube[idx] = cube[:, :3]
        self.finished[idx] = False
        self.outcome[idx] = 0
        if self.__dict__.get("end_q") is not None and place.any():
            sel = place & (torch.rand(n, generator=self.gen).to(self.device) < PICK_END_FRAC)
            if sel.any():
                e = idx[sel]
                j = torch.randint(self.end_q.shape[0], (e.numel(),), generator=self.gen).to(self.device)
                arm = torch.tensor(self.q_arm, device=self.device)
                q[e] = self.end_q[j]
                qd[e] = self.end_qd[j]
                self.target[e] = self.end_target[j]
                self.arm_target[e] = self.end_q[j][:, arm]
                self.jaw_goal[e] = self.end_goal[j]
                self.settle[e] = SETTLE_PIN + SETTLE_HOLD  # no settling: as at a handover, the cube is already held
                self.prev_cube[e] = self.end_q[j][:, self.q_cube:self.q_cube + 3]
        self.states[1].joint_q.assign(self.states[0].joint_q)
        self.states[1].joint_qd.assign(self.states[0].joint_qd)
        art = torch.zeros(self.model.articulation_count, dtype=torch.bool, device=self.device)
        art.view(self.num_envs, self.art_per_world)[idx] = True
        newton.eval_fk(self.model, self.states[0].joint_q, self.states[0].joint_qd, self.states[0], mask=wp.from_torch(art))

    def _place_bank(self, size: int):
        """Solve size place starts once: cube and box placements, and arm poses holding the cube with the grasp frame
        pointing down at the cube's centre, from PLACE_FLOOR to PLACE_TOP, its jaws facing the pair of cube faces
        nearest the arm's radial direction. Placements the arm cannot reach are dropped. Solving IK at every reset
        made a training iteration take minutes, so resets draw from this bank instead."""
        dev = self.device
        xyyaw, box, q = [], [], []
        have, tries = 0, 0
        while have < size and tries < 6:
            tries += 1
            c, b = T.sample_placements(self.rng, size)
            c = torch.tensor(c, dtype=torch.float32, device=dev)
            b = torch.tensor(b, dtype=torch.float32, device=dev)
            h = PLACE_FLOOR + (PLACE_TOP - PLACE_FLOOR) * torch.rand(size, generator=self.gen).to(dev)
            radial = torch.atan2(c[:, 1], c[:, 0])
            rel = torch.remainder(c[:, 2] - radial + math.pi / 4, math.pi / 2) - math.pi / 4
            target = kin.pointing_down(torch.stack([c[:, 0], c[:, 1], h], -1), radial + rel)
            qs, perr, rerr = self.arm.ik(target, self.home_q.expand(size, 6), iterations=60)
            ok = (perr < 2.5e-3) & (rerr < 0.02)
            xyyaw.append(c[ok]); box.append(b[ok]); q.append(qs[ok])
            have += int(ok.sum())
        if have == 0:
            raise RuntimeError("no reachable place start: check the twin's DH rows and joint limits")
        self.bank_xyyaw = torch.cat(xyyaw)[:size]
        self.bank_box = torch.cat(box)[:size]
        self.bank_q = torch.cat(q)[:size]
        self.place_unreached = 0

    def _place_starts(self, n: int):
        """n place starts drawn from the bank, after a little joint noise; the cube follows the grasp frame.
        Returns the cube placements, box centres, arm joint positions and cube poses."""
        dev = self.device
        if not hasattr(self, "bank_q"):
            self._place_bank(min(16384, max(1024, 4 * self.num_envs)))
        j = torch.randint(self.bank_q.shape[0], (n,), generator=self.gen).to(dev)
        q_out = self.bank_q[j] + PLACE_NOISE * (2 * torch.rand(n, 6, generator=self.gen) - 1).to(dev)
        q_out = torch.max(torch.min(q_out, self.upper), self.lower)
        G = self.arm.fk(q_out)
        cube = torch.zeros(n, 7, device=dev)
        cube[:, :3] = G[:, :3, 3]
        cube[:, 2] = torch.clamp(cube[:, 2], min=T.TABLE_Z + T.CUBE_EDGE / 2 + P.HELD_CLEARANCE)
        cube[:, 3:] = yaw_quat(torch.atan2(G[:, 1, 0], G[:, 0, 0]))
        return self.bank_xyyaw[j], self.bank_box[j], q_out, cube

    def _pick_end_bank(self, path: Path, rounds: int = 2):
        """Run the pick skill at path in every world and keep each world's state at the moment pick succeeds,
        which is where the grader hands over to place: joint positions and velocities, drive targets and jaw goal."""
        from twin_tools.skill import load_skill

        act = load_skill(path, device=self.device)
        auto = self.auto_reset
        self.auto_reset = False
        qs, qds, targets, goals = [], [], [], []
        for _ in range(rounds):
            self.phase[:] = PICK
            self.reset_all()
            obs = self.get_observations()["policy"]
            for _ in range(int(round(EPISODE_S / CONTROL_DT)) + 1):
                obs, _, done, _ = self.step(act(obs))
                obs = obs["policy"]
                got = done & (self.outcome == 1)
                if got.any():
                    q, qd, _ = self._view(self.states[0])
                    qs.append(q[got].clone()); qds.append(qd[got].clone())
                    targets.append(self.target[got].clone()); goals.append(self.jaw_goal[got].clone())
                if self.finished.all():
                    break
        self.auto_reset = auto
        self.phase[:] = PLACE
        if not qs:
            raise RuntimeError(f"{path} never succeeded at pick: no handover states for place")
        self.end_q, self.end_qd = torch.cat(qs), torch.cat(qds)
        self.end_target, self.end_goal = torch.cat(targets), torch.cat(goals)
        print(f"place: {self.end_q.shape[0]} handover states from {path}")

    def handover(self, mask: torch.Tensor):
        """Hand worlds from pick to place without a reset, as the grader does: the arm targets restart at the joint
        positions, the last action at zero, and place gets its own time."""
        idx = torch.nonzero(mask).squeeze(-1)
        q, _, _ = self._view(self.states[0])
        a = torch.tensor(self.q_arm, device=self.device)
        self.phase[idx] = PLACE
        self.arm_target[idx] = q[idx[:, None], a]
        self.last_action[idx] = 0.0
        self.episode_length_buf[idx] = 0
        self.streak[idx] = 0
        self.settle[idx] = SETTLE_PIN + SETTLE_HOLD  # no settling: the cube is already held
        self.finished[idx] = False
        self.outcome[idx] = 0

    # ---------------------------------------------------------------- stepping

    def observe(self) -> dict:
        q, qd, body = self._view(self.states[0])
        gb = body[:, self.gripper_body]
        R = P.axes(gb[:, 3:7]).transpose(1, 2)  # the gripper base's rotation matrix: its columns are its axes
        grasp_pos = gb[:, :3] + torch.einsum("nij,j->ni", R, self.T_bg[:3, 3])
        grasp_quat = gb[:, 3:7]  # the grasp offset has no rotation (build_gripper's grasp frame is the base's)
        return dict(q=q, qd=qd, body=body, grasp_pos=grasp_pos, grasp_quat=grasp_quat,
                    cube=body[:, self.cube_body], box=body[:, self.box_body],
                    jaws=[(body[:, b], j) for b, j in zip(self.jaw_bodies, self.jaws)])

    def obs_tensor(self, o: dict) -> torch.Tensor:
        q, qd = o["q"], o["qd"]
        arm_q, arm_qd = q[:, self.q_arm], qd[:, self.qd_arm]
        jaw = (q[:, self.q_jaw[0]] + q[:, self.q_jaw[1]]).unsqueeze(-1)
        obs = torch.cat([arm_q, arm_qd, jaw, o["grasp_pos"], o["grasp_quat"], o["cube"][:, :3], o["cube"][:, 3:7],
                         o["box"][:, :3], self.last_action], -1)
        return torch.nan_to_num(obs, nan=0.0, posinf=0.0, neginf=0.0)

    def get_observations(self) -> TensorDict:
        return TensorDict({"policy": self.obs_tensor(self.observe())}, batch_size=[self.num_envs])

    def _launch_substeps(self):
        """The 20 solver steps of one control step, each after the jaw ramp and the cube pin. Even, so the
        current state is states[0] again at the end, and the same launches can be captured as one CUDA graph."""
        rate = self.stroke * DT / S.JAW_RAMP_S
        for k in range(SUBSTEPS):
            a, b = self.states[k % 2], self.states[(k + 1) % 2]
            wp.launch(_ramp, dim=2 * self.num_envs, inputs=[self.control.joint_target_q, self._goal, self._jaw_idx,
                                                             self.C, rate], device=self.device)
            wp.launch(_pin, dim=self.num_envs, inputs=[a.joint_q, a.joint_qd, self._pin_pose, self._pin_mask, self.C,
                                                       self.D, self.q_cube, self.qd_cube], device=self.device)
            self.solver.step(a, b, self.control, None, DT)

    def _substeps(self, pinned: torch.Tensor):
        self.pin_mask.copy_(pinned.to(self.pin_mask.dtype))
        if not wp.get_device(self.device).is_cuda or os.environ.get("AR4_NO_GRAPH"):
            self._launch_substeps()
            return
        if self._graph is None:
            self._launch_substeps()  # once outside the capture, so every kernel is compiled and every buffer exists
            with wp.ScopedCapture(device=self.device) as capture:
                self._launch_substeps()
            self._graph = capture.graph
        wp.capture_launch(self._graph)

    def step(self, actions: torch.Tensor):
        a = torch.clamp(actions.to(self.device), -1.0, 1.0)
        settling = self.settle < SETTLE_PIN + SETTLE_HOLD
        a = torch.where(settling.unsqueeze(-1), torch.zeros_like(a), a)
        self.arm_target = torch.max(torch.min(self.arm_target + a[:, :6] * self.vmax * CONTROL_DT, self.upper), self.lower)
        self.target[:, self.q_arm] = self.arm_target
        self.jaw_goal.copy_(torch.where(settling, 0.0, torch.where(a[:, 6] >= 0, self.stroke, 0.0)))
        self._substeps(self.settle < SETTLE_PIN)
        self.settle = torch.clamp(self.settle + 1, max=SETTLE_PIN + SETTLE_HOLD)
        self.episode_length_buf += 1

        o = self.observe()
        cube, box = o["cube"], o["box"]
        speed = (cube[:, :3] - self.prev_cube).norm(dim=-1) / CONTROL_DT
        self.prev_cube = cube[:, :3].clone()
        finite = torch.isfinite(o["body"].view(self.num_envs, -1)).all(-1) & torch.isfinite(o["q"]).all(-1)
        holding = P.holding(o["jaws"], cube)
        empty = P.gripper_empty(o["jaws"], cube)
        inside = P.inside(cube, box, speed)
        goal = torch.where(self.phase == PICK, holding, inside & empty) & ~settling
        self.streak = torch.where(goal, self.streak + 1, torch.zeros_like(self.streak))

        reward, terms = self._reward(o, a, cube, box, holding, empty, inside)
        reward = torch.where(settling | ~finite, torch.zeros_like(reward), reward)

        success = self.streak >= HOLD_STEPS
        timeout = self.episode_length_buf >= self.max_episode_length
        lost = cube[:, :3].norm(dim=-1) > LOST
        done = (success | timeout | lost | ~finite) & ~self.finished
        outcome = torch.where(~finite, 4, torch.where(success, 1, torch.where(lost, 3, 2)))
        self.outcome = torch.where(done, outcome, self.outcome)
        self.last_action = torch.where(settling.unsqueeze(-1), torch.zeros_like(a), a)

        log = {f"/reward/{k}": v.mean() for k, v in terms.items()}
        if done.any():
            log["/episode/success"] = success[done].float().mean()
            log["/episode/lost"] = lost[done].float().mean()
            log["/episode/nonfinite"] = (~finite[done]).float().mean()
        log["/state/holding"] = holding.float().mean()
        extras = {"time_outs": (timeout | success) & done, "log": log}
        if self.auto_reset:
            self.reset(done)
        else:
            self.finished |= done
        obs = TensorDict({"policy": self.obs_tensor(self.observe())}, batch_size=[self.num_envs])
        return obs, torch.nan_to_num(reward), done, extras

    def _reward(self, o, a, cube, box, holding, empty, inside):
        q, qd = o["q"], o["qd"]
        action_rate = ((a - self.last_action) ** 2).sum(-1)
        joint_vel = (qd[:, self.qd_arm] ** 2).sum(-1) + (qd[:, self.qd_jaw] ** 2).sum(-1)
        bottom = P.cube_bottom(cube) - T.TABLE_Z
        reach = 1 - torch.tanh((o["grasp_pos"] - cube[:, :3]).norm(dim=-1) / 0.1)
        aim = box[:, :3] + torch.tensor([0.0, 0.0, 0.08], device=self.device)
        d = (cube[:, :3] - aim).norm(dim=-1)
        release = P.over_opening(cube, box) & P.below_rim(cube, box) & empty
        pick_terms = dict(reaching=reach, lifted=(bottom > 0.04).float(), holding=holding.float(),
                          action_rate=action_rate, joint_vel=joint_vel)
        place_terms = dict(tracking_coarse=1 - torch.tanh(d / 0.3), tracking_fine=1 - torch.tanh(d / 0.05),
                           release=release.float(), placed=(inside & empty).float(), action_rate=action_rate,
                           joint_vel=joint_vel)
        r_pick = sum(W_PICK[k] * v for k, v in pick_terms.items())
        r_place = sum(W_PLACE[k] * v for k, v in place_terms.items())
        reward = torch.where(self.phase == PICK, r_pick, r_place) * CONTROL_DT
        terms = pick_terms if self.skill == "pick" else place_terms
        return reward, terms

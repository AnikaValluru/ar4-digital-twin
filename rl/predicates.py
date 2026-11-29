"""The PDDL predicates as checks on Newton state: one boolean per world. The one copy everything uses.

The environment resets each world into an action's precondition with these, rewards and ends episodes with them,
the executor refuses an action whose precondition is false with them, and the judge decides each episode from the
logged state with them. They follow the pipeline guide's definitions and tolerances.

Everything is a torch tensor with the world as the first dimension. Poses are (px, py, pz, qx, qy, qz, qw), the
order Warp and Newton use. The cube is a box of edge CUBE_EDGE; each jaw is the box of its one collision shape,
on the jaw's body, with x along the gripper's opening axis. The box (the container) has its frame at the centre of
its bottom face.
"""

from __future__ import annotations

from dataclasses import dataclass

import torch

from twin_tools.task import BOX_INNER, BOX_WALL_HEIGHT, CUBE_EDGE, TABLE_Z

ON_HEIGHT = 0.003      # m the cube's lowest point may sit above the table and still be on it
AT_REST = 0.05         # m/s
TOUCH = 0.002          # m: a jaw's face touches the cube when its gap or its penetration is at most this
HELD_CLEARANCE = 0.01  # m the held cube's lowest point must be above the table
CLEAR = 0.002          # m a jaw must be clear of the cube by, along some axis of its frame, for gripper-empty
WALL_SLACK = 0.001     # m the cube may sit into a wall of the box and still be inside it


def quat_rotate(q: torch.Tensor, v: torch.Tensor) -> torch.Tensor:
    """Rotate vectors v (..., 3) by unit quaternions q (..., 4) in (x, y, z, w) order."""
    u, w = q[..., :3], q[..., 3:4]
    t = 2.0 * torch.cross(u, v, dim=-1)
    return v + w * t + torch.cross(u, t, dim=-1)


def quat_mul(a: torch.Tensor, b: torch.Tensor) -> torch.Tensor:
    ax, ay, az, aw = a.unbind(-1)
    bx, by, bz, bw = b.unbind(-1)
    return torch.stack([aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
                        aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz], -1)


def axes(q: torch.Tensor) -> torch.Tensor:
    """The frame's x, y and z axes in world coordinates, (..., 3, 3) with axis i in [..., i, :]."""
    eye = torch.eye(3, dtype=q.dtype, device=q.device).expand(*q.shape[:-1], 3, 3)
    return quat_rotate(q.unsqueeze(-2).expand(*q.shape[:-1], 3, 4), eye)


def box_support(q: torch.Tensor, half: torch.Tensor, d: torch.Tensor) -> torch.Tensor:
    """max over the box's points of (p - centre) . d, for a box with orientation q and half extents half (..., 3)."""
    return (half * (axes(q) @ d.unsqueeze(-1)).squeeze(-1).abs()).sum(-1)


def cube_corners(cube: torch.Tensor) -> torch.Tensor:
    """The cube's eight corners in world coordinates, (worlds, 8, 3)."""
    h = CUBE_EDGE / 2
    signs = torch.tensor([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], dtype=cube.dtype,
                         device=cube.device) * h
    q = cube[:, None, 3:7].expand(-1, 8, 4)
    return cube[:, None, :3] + quat_rotate(q, signs.expand(cube.shape[0], 8, 3))


def cube_bottom(cube: torch.Tensor) -> torch.Tensor:
    """Height of the cube's lowest corner: a tilted cube sits lower than its centre suggests."""
    return cube_corners(cube)[..., 2].min(-1).values


@dataclass
class Jaw:
    """A jaw's collision box on its body: half extents (along the gripper's x, y, z) and its closing sign along x."""
    half: tuple[float, float, float]
    closing: float  # +1 if the jaw closes toward its body's +x, -1 toward -x


def jaw_depth(jaw_pose: torch.Tensor, jaw: Jaw, cube: torch.Tensor) -> torch.Tensor:
    """How far the jaw's inner face has passed the cube's near face along the closing direction: positive is
    penetration, negative a gap."""
    ax = axes(jaw_pose[:, 3:7])
    c = ax[:, 0] * jaw.closing  # the closing direction in the world
    half = torch.tensor(jaw.half, dtype=cube.dtype, device=cube.device)
    face = (jaw_pose[:, :3] * c).sum(-1) + jaw.half[0]
    cube_half = torch.full_like(half, CUBE_EDGE / 2).expand(cube.shape[0], 3)
    near = (cube[:, :3] * c).sum(-1) - box_support(cube[:, 3:7], cube_half, c)
    del half
    return face - near


def over_face(jaw_pose: torch.Tensor, jaw: Jaw, cube: torch.Tensor) -> torch.Tensor:
    """Whether the cube's centre lies over the jaw's inner face: within the face along the jaw's y and z."""
    ax = axes(jaw_pose[:, 3:7])
    rel = cube[:, :3] - jaw_pose[:, :3]
    return ((rel * ax[:, 1]).sum(-1).abs() <= jaw.half[1]) & ((rel * ax[:, 2]).sum(-1).abs() <= jaw.half[2])


def jaw_clear(jaw_pose: torch.Tensor, jaw: Jaw, cube: torch.Tensor) -> torch.Tensor:
    """Whether the jaw is clear of the cube by more than CLEAR along some axis of the jaw's frame."""
    ax = axes(jaw_pose[:, 3:7])
    rel = cube[:, :3] - jaw_pose[:, :3]
    cube_half = torch.full((cube.shape[0], 3), CUBE_EDGE / 2, dtype=cube.dtype, device=cube.device)
    clear = []
    for i in range(3):
        e = ax[:, i]
        gap = (rel * e).sum(-1).abs() - jaw.half[i] - box_support(cube[:, 3:7], cube_half, e)
        clear.append(gap > CLEAR)
    return clear[0] | clear[1] | clear[2]


def on(cube: torch.Tensor, speed: torch.Tensor) -> torch.Tensor:
    """The cube rests on the table."""
    return (cube_bottom(cube) - TABLE_Z <= ON_HEIGHT) & (speed < AT_REST)


def holding(jaws: list[tuple[torch.Tensor, Jaw]], cube: torch.Tensor) -> torch.Tensor:
    """Each jaw's face touches the cube, the cube's centre lies over both faces, and the cube is off the table."""
    ok = cube_bottom(cube) - TABLE_Z >= HELD_CLEARANCE
    for pose, jaw in jaws:
        ok = ok & (jaw_depth(pose, jaw, cube).abs() <= TOUCH) & over_face(pose, jaw, cube)
    return ok


def gripper_empty(jaws: list[tuple[torch.Tensor, Jaw]], cube: torch.Tensor) -> torch.Tensor:
    """Neither jaw touches the cube."""
    ok = torch.ones(cube.shape[0], dtype=torch.bool, device=cube.device)
    for pose, jaw in jaws:
        ok = ok & jaw_clear(pose, jaw, cube)
    return ok


def over_opening(cube: torch.Tensor, box: torch.Tensor) -> torch.Tensor:
    """The cube's centre is over the box's opening, in the box's frame."""
    rel = quat_rotate(_conj(box[:, 3:7]), cube[:, :3] - box[:, :3])
    return (rel[:, 0].abs() <= BOX_INNER / 2) & (rel[:, 1].abs() <= BOX_INNER / 2)


def below_rim(cube: torch.Tensor, box: torch.Tensor) -> torch.Tensor:
    return cube_bottom(cube) < box[:, 2] + BOX_WALL_HEIGHT


def inside(cube: torch.Tensor, box: torch.Tensor, speed: torch.Tensor) -> torch.Tensor:
    """The cube's footprint lies inside the box's inner walls, its bottom is below the rim, and it is at rest.
    (The PDDL predicate is in; in is a Python keyword.)"""
    corners = cube_corners(cube) - box[:, None, :3]
    rel = quat_rotate(_conj(box[:, None, 3:7]).expand(-1, 8, 4), corners)
    limit = BOX_INNER / 2 + WALL_SLACK
    footprint = (rel[..., 0].abs() <= limit).all(-1) & (rel[..., 1].abs() <= limit).all(-1)
    return footprint & below_rim(cube, box) & (speed < AT_REST)


def _conj(q: torch.Tensor) -> torch.Tensor:
    return torch.cat([-q[..., :3], q[..., 3:]], -1)

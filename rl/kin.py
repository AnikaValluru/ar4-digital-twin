"""Batched forward and inverse kinematics of the twin's grasp frame, in torch.

The arm's chain is the standard DH table on the kDB's joint pages (the same twin_tools.dh rows build.py uses), and
the grasp frame sits on link 6 at the fixed offset build_gripper() returns. Inverse kinematics is damped least
squares on the 6-D error (position and rotation vector), solved for every world at once, so a reset can solve
thousands of poses in one call.
"""

from __future__ import annotations

import math

import torch


def dh_transform(theta: torch.Tensor, d: float, a: float, alpha: float) -> torch.Tensor:
    ct, st = torch.cos(theta), torch.sin(theta)
    ca, sa = math.cos(alpha), math.sin(alpha)
    z, o = torch.zeros_like(theta), torch.ones_like(theta)
    return torch.stack([torch.stack([ct, -st * ca, st * sa, a * ct], -1),
                        torch.stack([st, ct * ca, -ct * sa, a * st], -1),
                        torch.stack([z, z + sa, z + ca, z + d], -1),
                        torch.stack([z, z, z, o], -1)], -2)


class Arm:
    def __init__(self, rows, grasp_offset: torch.Tensor, lower: torch.Tensor, upper: torch.Tensor):
        """rows: six (theta_offset, alpha, d, a) in rad and m; grasp_offset: 4x4 pose of the grasp frame on link 6."""
        self.rows = [tuple(float(v) for v in r) for r in rows]
        self.grasp_offset = grasp_offset
        self.lower, self.upper = lower, upper

    def fk(self, q: torch.Tensor) -> torch.Tensor:
        """The grasp frame, (worlds, 4, 4), for arm joint positions q (worlds, 6)."""
        T = torch.eye(4, dtype=q.dtype, device=q.device).expand(q.shape[0], 4, 4)
        for i, (theta0, alpha, d, a) in enumerate(self.rows):
            T = T @ dh_transform(q[:, i] + theta0, d, a, alpha)
        return T @ self.grasp_offset.to(q)

    def ik(self, target: torch.Tensor, q0: torch.Tensor, iterations: int = 60, damping: float = 0.05,
           rot_weight: float = 0.2) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        """Joint positions that put the grasp frame at target (worlds, 4, 4), from q0, within the joint limits.
        Returns q and the position (m) and rotation (rad) errors left."""
        q = q0.clone()
        eps = 1e-4
        for _ in range(iterations):
            err = self._error(self.fk(q), target, rot_weight)
            J = torch.empty(q.shape[0], 6, 6, dtype=q.dtype, device=q.device)
            for j in range(6):
                dq = torch.zeros_like(q)
                dq[:, j] = eps
                J[:, :, j] = (self._error(self.fk(q + dq), target, rot_weight) - err) / eps
            JT = J.transpose(1, 2)
            step = -JT @ torch.linalg.solve(J @ JT + damping**2 * torch.eye(6, dtype=q.dtype, device=q.device), err.unsqueeze(-1))
            q = torch.max(torch.min(q + step.squeeze(-1), self.upper.to(q)), self.lower.to(q))
        T = self.fk(q)
        pos = (T[:, :3, 3] - target[:, :3, 3]).norm(dim=-1)
        rot = self._error(T, target, 1.0)[:, 3:].norm(dim=-1)
        return q, pos, rot

    @staticmethod
    def _error(T: torch.Tensor, target: torch.Tensor, rot_weight: float) -> torch.Tensor:
        dp = T[:, :3, 3] - target[:, :3, 3]
        R = target[:, :3, :3].transpose(1, 2) @ T[:, :3, :3]  # the rotation from target to current
        cos = ((R.diagonal(dim1=1, dim2=2).sum(-1) - 1) / 2).clamp(-1 + 1e-7, 1 - 1e-7)
        angle = torch.acos(cos)
        v = torch.stack([R[:, 2, 1] - R[:, 1, 2], R[:, 0, 2] - R[:, 2, 0], R[:, 1, 0] - R[:, 0, 1]], -1)
        axis = v / (2 * torch.sin(angle).clamp_min(1e-6)).unsqueeze(-1)
        return torch.cat([dp, rot_weight * axis * angle.unsqueeze(-1)], -1)


def pointing_down(pos: torch.Tensor, yaw: torch.Tensor) -> torch.Tensor:
    """Grasp-frame targets (worlds, 4, 4): z pointing down, the jaws' opening axis x at yaw about the world z."""
    n = pos.shape[0]
    T = torch.zeros(n, 4, 4, dtype=pos.dtype, device=pos.device)
    c, s = torch.cos(yaw), torch.sin(yaw)
    T[:, 0, 0], T[:, 1, 0] = c, s           # x
    T[:, 0, 1], T[:, 1, 1] = s, -c          # y = z cross x, with z = (0, 0, -1)
    T[:, 2, 2] = -1.0                       # z
    T[:, :3, 3] = pos
    T[:, 3, 3] = 1.0
    return T

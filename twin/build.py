"""The AR4 twin. twin-check loads this file and calls build() and build_gripper().

The arm
    One body per link page: base (frame 0, welded to the world) and link-1 to link-6, each placed at
    its standard DH frame T_0n at q = 0 (twin_tools.dh, from the DH rows on joints/j1.md to j6.md).
    Joint Jn turns link n about z of frame n-1, with its limits, effort limit and velocity limit read
    from joints/j<n>.md. Each body's shape is the link's mesh, cad/<stem>.stl (millimetres, origin at
    the link's DH frame, as twin-sync requires), with the density of the link's Material page. Until a
    mesh exists, a stand-in capsule runs from the joint's axis to the next one, so the twin can be
    checked before the CAD is done; the build prints which links use one.

    The arm's shapes give it mass but do not collide (has_shape_collision off): concave link meshes as
    contacts make the passive drop stiff and unstable, and the task only needs the gripper to touch
    the cube. Turn collisions on for a link if your environment needs it to touch the table.

The gripper
    Built the same way on the arm (on link-6, at frame 6, whose z points out of the flange) and alone
    (on the world), so twin-check's gripper comparison sees one gripper. A base box, then two jaws on
    prismatic joints JAW1 and JAW2 that open along x. A jaw's coordinate is its opening from closed:
    0 closed, jaw_stroke open. Every size is read from the Gripper page, measured from the gripper's
    STEP files; the jaws' contact boxes are what touches the cube, and cad/gripper/jaw1.stl and
    jaw2.stl, if they exist, are drawn on the jaws without colliding.

Every limit, effort limit, velocity limit and density is the float twin_tools.kdb.si returned,
passed to the builder unchanged, as twin-check's trace requires. Sizes are read with si too, so each
number has a source.
"""

from __future__ import annotations

import posixpath
from pathlib import Path

import numpy as np
import warp as wp

import newton
from twin_tools import dh
from twin_tools import kdb
from twin_tools.kdb import si

REPO = Path(__file__).resolve().parent.parent
CAD = REPO / "cad"
GRIPPER_PAGE = "grippers/gripper.md"
MM = 1e-3  # FreeCAD exports STL in millimetres

# Stand-in shapes for links without a mesh yet. These sizes are not kDB values, and they go away
# with the meshes: twin-check traces densities and limits, not shape sizes.
STAND_IN_RADIUS = 0.03  # m
BASE_STAND_IN = (0.07, 0.07, 0.05)  # m half extents of the base's stand-in box, below frame 0
# Solver settings, not part properties, so they are not kDB values. A small armature (kg m^2) keeps the
# passive drop smooth. Stiff limits act as the hard stops: with Newton's soft defaults a heavy link falling
# onto its limit overshoots it by more than twin-check's 0.05 rad. Light damping (N m s/rad) stands in for the
# gearboxes resisting being back-driven.
ARMATURE = 0.01
LIMIT_KE, LIMIT_KD = 1e5, 1e3
DAMPING = 1.0


def pose(m: np.ndarray) -> wp.transform:
    """A 4x4 homogeneous matrix as a Warp transform."""
    q = wp.quat_from_matrix(wp.mat33(*[float(x) for x in m[:3, :3].flatten()]))
    return wp.transform(tuple(float(x) for x in m[:3, 3]), q)


def material_of(page: str) -> str:
    """The Material page a Link or Gripper page names, as a path from the kDB root."""
    ref = kdb.page(page)[0].get("material")
    if not ref:
        raise kdb.KdbError(f"{page} names no material")
    ref = str(ref)
    if ref.startswith("/"):
        return ref.lstrip("/")
    return posixpath.normpath(posixpath.join(posixpath.dirname(page), ref))


def mesh(path: Path) -> newton.Mesh | None:
    return newton.Mesh.create_from_file(str(path)) if path.is_file() else None


def shape_cfg(density: float, collide: bool) -> newton.ModelBuilder.ShapeConfig:
    return newton.ModelBuilder.ShapeConfig(density=density, has_shape_collision=collide, has_particle_collision=False)


def add_link_shape(builder, body: int, stem: str, density: float, segment: np.ndarray | None) -> bool:
    """The link's mesh, or a stand-in when cad/<stem>.stl does not exist. Returns whether the mesh was used.
    segment is the previous joint's axis origin in this link's frame, where the stand-in capsule starts."""
    cfg = shape_cfg(density, collide=False)
    m = mesh(CAD / f"{stem}.stl")
    if m is not None:
        builder.add_shape_mesh(body, mesh=m, scale=(MM, MM, MM), cfg=cfg, label=stem)
        return True
    if segment is None:  # the base: a box under frame 0
        hx, hy, hz = BASE_STAND_IN
        builder.add_shape_box(body, xform=wp.transform((0.0, 0.0, -hz), wp.quat_identity()), hx=hx, hy=hy, hz=hz,
                              cfg=cfg, label=stem)
        return False
    length = float(np.linalg.norm(segment))
    if length < 1e-6:  # a link with no length (a = d = 0): a sphere at its joint
        builder.add_shape_sphere(body, radius=STAND_IN_RADIUS, cfg=cfg, label=stem)
        return False
    # a capsule from the segment's start to this frame's origin; Newton's capsule runs along its local z
    direction = -segment / length
    rot = wp.quat_between_vectors(wp.vec3(0.0, 0.0, 1.0), wp.vec3(*[float(x) for x in direction]))
    centre = tuple(float(x) for x in segment / 2)
    builder.add_shape_capsule(body, xform=wp.transform(centre, rot), radius=STAND_IN_RADIUS,
                              half_height=length / 2, cfg=cfg, label=stem)
    return False


def add_gripper(builder: newton.ModelBuilder, parent: int, xform: wp.transform) -> wp.transform:
    """The servo gripper on body parent (-1 for the world) at xform in the parent's frame. In the gripper's frame
    z points out of the gripper and the jaws open along x. Returns the grasp frame in world coordinates, at the
    parent's build pose: midway between the jaws' inner faces, halfway along their contact length, z outward."""
    page = GRIPPER_PAGE
    stroke, force, speed = si(page, "jaw_stroke"), si(page, "jaw_force"), si(page, "jaw_speed")
    density = si(material_of(page), "density")
    base_len, base_wid, base_hgt = si(page, "base_length"), si(page, "base_width"), si(page, "base_height")
    jaw_thk, jaw_wid, jaw_len = si(page, "jaw_thickness"), si(page, "jaw_width"), si(page, "jaw_length")
    gap = si(page, "jaw_closed_gap")

    world = builder.body_q[parent] if parent >= 0 else wp.transform_identity()
    base_x = wp.transform_multiply(world, xform)
    at = lambda x, z: wp.transform((x, 0.0, z), wp.quat_identity())

    base = builder.add_link(xform=base_x, label="gripper_base")
    builder.add_shape_box(base, xform=at(0.0, base_hgt / 2), hx=base_len / 2, hy=base_wid / 2, hz=base_hgt / 2,
                          cfg=shape_cfg(density, collide=True), label="gripper_base")
    builder.add_joint_fixed(parent, base, parent_xform=xform, label="gripper_mount")

    for n, side in ((1, 1.0), (2, -1.0)):
        rest = at(side * (gap / 2 + jaw_thk / 2), base_hgt + jaw_len / 2)  # the jaw's centre when closed
        jaw = builder.add_link(xform=wp.transform_multiply(base_x, rest), label=f"jaw{n}")
        builder.add_shape_box(jaw, hx=jaw_thk / 2, hy=jaw_wid / 2, hz=jaw_len / 2,
                              cfg=shape_cfg(density, collide=True), label=f"jaw{n}_pad")
        look = mesh(CAD / "gripper" / f"jaw{n}.stl")
        if look is not None:  # drawn only: the box above is the contact, and already gives the jaw its mass
            builder.add_shape_mesh(jaw, mesh=look, scale=(MM, MM, MM), cfg=shape_cfg(0.0, collide=False),
                                   label=f"jaw{n}_mesh")
        builder.add_joint_prismatic(base, jaw, parent_xform=rest, axis=(side, 0.0, 0.0), label=f"JAW{n}",
                                    limit_lower=0.0, limit_upper=stroke, effort_limit=force, velocity_limit=speed,
                                    armature=ARMATURE)
    return wp.transform_multiply(base_x, at(0.0, base_hgt + jaw_len / 2))


def build_arm(builder: newton.ModelBuilder) -> int:
    """The base and links 1 to 6 with joints J1 to J6. Returns link-6's body."""
    pages = [f"joints/j{n}.md" for n in range(1, 7)]
    rows = [dh.row(p) for p in pages]
    frames = dh.frames(rows, [0.0] * 6)
    stand_ins = []

    base = builder.add_link(xform=pose(frames[0]), label="base")
    if not add_link_shape(builder, base, "base", si(material_of("links/base.md"), "density"), None):
        stand_ins.append("base")
    builder.add_joint_fixed(-1, base, label="base_mount")

    parent = base
    for n in range(1, 7):
        stem, page = f"link-{n}", pages[n - 1]
        link = builder.add_link(xform=pose(frames[n]), label=stem)
        start = (np.linalg.inv(frames[n]) @ frames[n - 1])[:3, 3]  # joint n's axis origin, in frame n
        if not add_link_shape(builder, link, stem, si(material_of(f"links/{stem}.md"), "density"), start):
            stand_ins.append(stem)
        builder.add_joint_revolute(
            parent, link, axis=(0.0, 0.0, 1.0),
            parent_xform=wp.transform_identity(),  # the parent body sits at frame n-1
            child_xform=pose(np.linalg.inv(frames[n]) @ frames[n - 1]),  # frame n-1, in link n's frame
            limit_lower=si(page, "lower_limit"), limit_upper=si(page, "upper_limit"),
            effort_limit=si(page, "effort_limit"), velocity_limit=si(page, "velocity_limit"),
            limit_ke=LIMIT_KE, limit_kd=LIMIT_KD, damping=DAMPING, armature=ARMATURE, label=f"J{n}")
        parent = link
    if stand_ins:
        print(f"build.py: no mesh in cad/ yet for {', '.join(stand_ins)}; using stand-in shapes")
    return parent


def build(builder: newton.ModelBuilder) -> None:
    flange = build_arm(builder)
    add_gripper(builder, flange, wp.transform_identity())  # frame 6: z points out of the flange
    builder.add_articulation(list(range(builder.joint_count)))


def build_gripper(builder: newton.ModelBuilder) -> wp.transform:
    grasp = add_gripper(builder, -1, wp.transform_identity())
    builder.add_articulation(list(range(builder.joint_count)))
    return grasp

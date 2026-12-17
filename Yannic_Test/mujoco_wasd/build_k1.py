#!/usr/bin/env python3
"""Convert K1_22dofmu.urdf into k1_wasd.xml for the MuJoCo WASD controller.

What this adds on top of the URDF:
  * floating base (free joint "root" on the trunk body)
  * 22 position actuators (one per revolute joint) with gains + URDF limits
  * collision filter: robot geoms collide with the floor only (no self-collision)
  * checker floor + a few colored landmark posts (visual motion reference)
  * keyframe "stand" with the feet exactly on the floor

Run from anywhere:  python3 build_k1.py
Re-run it whenever the URDF changes.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import mujoco
import numpy as np

HERE = Path(__file__).resolve().parent
TEST_DIR = HERE.parent
URDF = TEST_DIR / "K1_22dofmu.urdf"
OUT = HERE / "k1_wasd.xml"

TIMESTEP = 0.002


def gains_for(joint_name: str) -> tuple[float, float]:
    """(kp, kv) for the position servo, scaled by limb."""
    if any(k in joint_name for k in ("hip", "knee", "ankle")):
        return 250.0, 12.0
    if "head" in joint_name:
        return 15.0, 1.5
    return 60.0, 4.0  # arms


def parse_urdf_limits(path: Path) -> dict[str, tuple[float, float, float]]:
    root = ET.parse(path).getroot()
    limits: dict[str, tuple[float, float, float]] = {}
    for j in root.findall("joint"):
        if j.get("type") not in ("revolute", "prismatic", "continuous"):
            continue
        lim = j.find("limit")
        if lim is None:
            continue
        lower = float(lim.get("lower", "0"))
        upper = float(lim.get("upper", "0"))
        effort = float(lim.get("effort", "0"))
        limits[j.get("name")] = (lower, upper, effort)
    return limits


def feet_offset(model: mujoco.MjModel, data: mujoco.MjData) -> float:
    """Lowest mesh vertex z when the base sits at z=0 -> spawn height."""
    zmin = np.inf
    for g in range(model.ngeom):
        if model.geom_type[g] != mujoco.mjtGeom.mjGEOM_MESH:
            continue
        mid = model.geom_dataid[g]
        adr = model.mesh_vertadr[mid]
        num = model.mesh_vertnum[mid]
        verts = model.mesh_vert[adr:adr + num]
        rot = data.geom_xmat[g].reshape(3, 3)
        world = verts @ rot.T + data.geom_xpos[g]
        zmin = min(zmin, float(world[:, 2].min()))
    if not np.isfinite(zmin):
        raise RuntimeError("no mesh geoms found - cannot determine foot height")
    return -zmin


def build() -> None:
    limits = parse_urdf_limits(URDF)
    spec = mujoco.MjSpec.from_file(str(URDF))
    # compile() resolves meshes relative to the URDF dir; meshdir is switched to
    # "../" only when writing the XML into Yannic_Test/mujoco_wasd/ (see below)

    spec.option.timestep = TIMESTEP
    spec.option.integrator = mujoco.mjtIntegrator.mjINT_IMPLICITFAST

    # --- floating base -----------------------------------------------------
    trunk = spec.body("trunk")
    trunk.add_freejoint(name="root")

    # --- collision filter: robot <-> floor only, no robot self-collision ----
    for g in spec.geoms:
        g.contype = 1
        g.conaffinity = 0

    # --- floor (finite box slab, top surface at z=0) + checker texture -----
    world = spec.worldbody
    spec.add_texture(
        name="floor_tex",
        type=mujoco.mjtTexture.mjTEXTURE_2D,
        builtin=mujoco.mjtBuiltin.mjBUILTIN_CHECKER,
        width=512,
        height=512,
        rgb1=[0.22, 0.27, 0.32],
        rgb2=[0.32, 0.39, 0.45],
    )
    floor_mat = spec.add_material(
        name="floor_mat",
        texrepeat=[64, 64],
        texuniform=True,
        reflectance=0.05,
        rgba=[0.8, 0.8, 0.8, 1.0],
    )
    # MjsMaterial.textures is indexed by mjtTextureRole (1 = mjTEXROLE_RGB)
    floor_mat.textures[int(mujoco.mjtTextureRole.mjTEXROLE_RGB)] = "floor_tex"
    world.add_geom(
        name="floor",
        type=mujoco.mjtGeom.mjGEOM_BOX,
        size=[16.0, 16.0, 0.05],
        pos=[0.0, 0.0, -0.05],
        material="floor_mat",
        contype=0,
        conaffinity=1,
    )

    # --- visual landmark posts (no collision) so motion is easy to see ----
    post_colors = {
        "post_red": [0.85, 0.15, 0.15, 1.0],
        "post_green": [0.15, 0.75, 0.25, 1.0],
        "post_blue": [0.2, 0.35, 0.9, 1.0],
        "post_yellow": [0.9, 0.8, 0.15, 1.0],
    }
    for i, (name, rgba) in enumerate(post_colors.items()):
        ang = i * np.pi / 2 + np.pi / 4
        world.add_geom(
            name=name,
            type=mujoco.mjtGeom.mjGEOM_BOX,
            size=[0.08, 0.08, 0.6],
            pos=[2.5 * np.cos(ang), 2.5 * np.sin(ang), 0.6],
            rgba=rgba,
            contype=0,
            conaffinity=0,
        )

    if len(spec.lights) == 0:
        world.add_light(name="sun", pos=[2.0, -2.0, 4.0], dir=[-0.4, 0.4, -1.0])

    # --- position actuators for all revolute joints ------------------------
    joint_names = [j.name for j in spec.joints if j.type == mujoco.mjtJoint.mjJNT_HINGE]
    missing = [n for n in joint_names if n not in limits]
    if missing:
        raise RuntimeError(f"joints without URDF <limit>: {missing}")

    for jn in joint_names:
        lower, upper, effort = limits[jn]
        kp, kv = gains_for(jn)
        act = spec.add_actuator(
            name="m_" + jn,
            target=jn,
            trntype=mujoco.mjtTrn.mjTRN_JOINT,
        )
        act.set_to_position(kp=kp, kv=kv)
        act.ctrlrange = [lower, upper]
        act.ctrllimited = True
        act.forcerange = [-effort, effort]
        act.forcelimited = True

    # --- spawn height + stand keyframe -------------------------------------
    probe_model = spec.compile()
    probe_data = mujoco.MjData(probe_model)
    mujoco.mj_resetData(probe_model, probe_data)
    probe_data.qpos[0:3] = [0.0, 0.0, 0.0]
    probe_data.qpos[3:7] = [1.0, 0.0, 0.0, 0.0]
    mujoco.mj_forward(probe_model, probe_data)
    z0 = feet_offset(probe_model, probe_data)

    root_jid = mujoco.mj_name2id(probe_model, mujoco.mjtObj.mjOBJ_JOINT, "root")
    assert root_jid >= 0 and probe_model.jnt_qposadr[root_jid] == 0, "root free joint must be first"
    nq = probe_model.nq
    qpos_stand = np.zeros(nq)
    qpos_stand[2] = z0
    qpos_stand[3] = 1.0  # quat w
    spec.add_key(name="stand", qpos=qpos_stand.tolist(), ctrl=[0.0] * probe_model.nu)

    # XML lives in Yannic_Test/mujoco_wasd/, meshes are in Yannic_Test/meshes/
    spec.modelfiledir = str(HERE)
    spec.meshdir = "../"
    xml = spec.to_xml()
    OUT.write_text(xml, encoding="utf-8")
    print(f"wrote {OUT}")

    # --- validation: reload from disk and run a free-standing check ---------
    model = mujoco.MjModel.from_xml_path(str(OUT))
    data = mujoco.MjData(model)
    mujoco.mj_resetDataKeyframe(model, data, 0)
    mujoco.mj_forward(model, data)

    mass = float(model.body_mass[1:].sum())
    print(f"nq={model.nq} nv={model.nv} nu={model.nu} ngeom={model.ngeom} nmesh={model.nmesh}")
    print(f"mass={mass:.2f} kg  spawn z0={z0:.4f} m  timestep={model.opt.timestep}")
    print("joint order:", [mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_JOINT, i) for i in range(model.njnt)])
    print("actuators:", [mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_ACTUATOR, i) for i in range(model.nu)])
    print("floor material texid:",
          int(model.mat_texid[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_MATERIAL, "floor_mat")][1]))

    # free physics: hold stand pose with position servos for 2 s
    for _ in range(int(2.0 / model.opt.timestep)):
        data.ctrl[:] = 0.0
        mujoco.mj_step(model, data)
    print(f"after 2s free stand: trunk pos={np.round(data.qpos[0:3], 4)} "
          f"quat={np.round(data.qpos[3:7], 4)} lowest z={feet_offset(model, data):.4f}")


if __name__ == "__main__":
    build()

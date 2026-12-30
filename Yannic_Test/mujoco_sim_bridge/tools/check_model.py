#!/usr/bin/env python3
"""Sanity check of the derived MJCF (model/k1_mujoco.xml).

What it does:
  1. loads the model, prints nq/nv/nu/joint order/mass
  2. computes the trunk height needed so the feet touch the floor (z=0)
     for the Walk prepare pose (policy.json prepare_state.joint_pos)
  3. optional --hold: applies the Walk PD gains (action.kp/kd) for N seconds
     at 50 Hz control (200 Hz physics, decimation 4) and reports whether the
     robot stays upright

Usage:
  python tools/check_model.py
  python tools/check_model.py --hold 3.0
"""
import argparse
import json
import math
import os

import mujoco
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_XML = os.path.join(HERE, "..", "model", "k1_mujoco.xml")
DEFAULT_POLICY = os.path.join(HERE, "..", "..", "..", "utils", "motion_board",
                              "policies", "Walk", "policy.json")


def lowest_mesh_z(model, data):
    mujoco.mj_kinematics(model, data)
    minz = float("inf")
    for g in range(model.ngeom):
        if model.geom_type[g] != mujoco.mjtGeom.mjGEOM_MESH:
            continue
        if model.geom_contype[g] == 0 and model.geom_conaffinity[g] == 0:
            continue  # skip visual-only geoms
        mid = model.geom_dataid[g]
        adr = model.mesh_vertadr[mid]
        num = model.mesh_vertnum[mid]
        verts = model.mesh_vert[adr:adr + num]
        pos = data.geom_xpos[g]
        mat = data.geom_xmat[g].reshape(3, 3)
        world = pos + verts @ mat.T
        minz = min(minz, float(world[:, 2].min()))
    return minz


def hinge_qpos_addr(model):
    """qpos addresses of the 22 hinge joints in actuator order."""
    addr = []
    for i in range(model.njnt):
        if model.jnt_type[i] == mujoco.mjtJoint.mjJNT_HINGE:
            addr.append(int(model.jnt_qposadr[i]))
    return addr


def compute_root_height(model, prepare_q):
    data = mujoco.MjData(model)
    hinge_addr = hinge_qpos_addr(model)
    data.qpos[:] = 0.0
    data.qpos[0:3] = [0.0, 0.0, 0.0]
    data.qpos[3:7] = [1.0, 0.0, 0.0, 0.0]
    for a, q in zip(hinge_addr, prepare_q):
        data.qpos[a] = q
    minz = lowest_mesh_z(model, data)
    return -minz


def quat_to_rpy(q):
    w, x, y, z = q
    roll = math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y))
    sinp = max(-1.0, min(1.0, 2 * (w * y - z * x)))
    pitch = math.asin(sinp)
    return roll, pitch


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--xml", default=DEFAULT_XML)
    ap.add_argument("--policy", default=DEFAULT_POLICY)
    ap.add_argument("--hold", type=float, default=0.0,
                    help="seconds to run the PD hold test (0 = skip)")
    args = ap.parse_args()

    with open(args.policy, encoding="utf-8") as f:
        pol = json.load(f)
    q_prepare = np.array(pol["prepare_state"]["joint_pos"], dtype=float)
    kp = np.array(pol["action"]["kp"], dtype=float)
    kd = np.array(pol["action"]["kd"], dtype=float)
    rate_hz = float(pol["rate_hz"])
    decimation = 4  # 200 Hz physics (timestep 0.005) -> 50 Hz control

    model = mujoco.MjModel.from_xml_path(args.xml)
    print(f"loaded {os.path.relpath(args.xml)}: nq={model.nq} nv={model.nv} nu={model.nu} "
          f"nbody={model.nbody} mass={model.body_mass.sum():.2f} kg")
    # joint order check vs policy order
    hinge_names = [mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_JOINT, i)
                   for i in range(model.njnt) if model.jnt_type[i] == mujoco.mjtJoint.mjJNT_HINGE]
    print(f"hinge joints ({len(hinge_names)}): {hinge_names[0]} ... {hinge_names[-1]}")
    print(f"timestep={model.opt.timestep}  gravity={model.opt.gravity}")

    z0 = compute_root_height(model, q_prepare)
    print(f"root height for prepare pose (feet on z=0): {z0:.4f} m")

    if args.hold <= 0:
        return

    data = mujoco.MjData(model)
    hinge_addr = hinge_qpos_addr(model)
    hinge_dof = [int(model.jnt_dofadr[i]) for i in range(model.njnt)
                 if model.jnt_type[i] == mujoco.mjtJoint.mjJNT_HINGE]
    data.qpos[0:3] = [0.0, 0.0, z0]
    data.qpos[3:7] = [1.0, 0.0, 0.0, 0.0]
    for a, q in zip(hinge_addr, q_prepare):
        data.qpos[a] = q
    mujoco.mj_forward(model, data)

    ctrl_lo = model.actuator_ctrlrange[:, 0]
    ctrl_hi = model.actuator_ctrlrange[:, 1]
    steps = int(round(args.hold / model.opt.timestep))
    control_steps = int(round(args.hold * rate_hz))
    max_tau = 0.0
    for k in range(control_steps):
        q = np.array([data.qpos[a] for a in hinge_addr])
        dq = np.array([data.qvel[d] for d in hinge_dof])
        tau = kp * (q_prepare - q) + kd * (0.0 - dq)
        tau = np.clip(tau, ctrl_lo, ctrl_hi)
        max_tau = max(max_tau, float(np.abs(tau).max()))
        data.ctrl[:] = tau
        for _ in range(decimation):
            mujoco.mj_step(model, data)

    r, p = quat_to_rpy(data.qpos[3:7])
    q = np.array([data.qpos[a] for a in hinge_addr])
    print(f"hold test {args.hold:.1f}s: z={data.qpos[2]:.3f} (start {z0:.3f}) "
          f"roll={r:+.3f} pitch={p:+.3f} rad  max|q-q_des|={np.abs(q - q_prepare).max():.3f} rad "
          f"max|tau|={max_tau:.1f} Nm")


if __name__ == "__main__":
    main()

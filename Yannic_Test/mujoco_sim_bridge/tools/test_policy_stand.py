#!/usr/bin/env python3
"""Closed-loop stand test: Walk ONNX policy against model/k1_mujoco.xml.

Replicates the board's PLAY loop in pure Python (no ROS):
  200 Hz physics (timestep 0.005, decimation 4) -> 50 Hz policy tick
  obs = PolicyEngine.build_obs(q, dq, rpy, gyro, cmd)
  action -> PolicyEngine.joint_targets(action) -> PD (action.kp/kd) -> ctrl
  action blend-in over action.blend_in_s from the prepare pose (like the board)

Usage:
  python tools/test_policy_stand.py [--seconds 5] [--policy-dir .../Walk]
"""
import argparse
import json
import math
import os
import sys

import mujoco
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_XML = os.path.join(HERE, "..", "model", "k1_mujoco.xml")
REPO_MOTION_BOARD = os.path.normpath(os.path.join(HERE, "..", "..", "..",
                                                  "utils", "motion_board"))
DEFAULT_POLICY_DIR = os.path.join(REPO_MOTION_BOARD, "policies", "Walk")


def quat_to_rpy(q):
    w, x, y, z = q
    roll = math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y))
    pitch = math.asin(max(-1.0, min(1.0, 2 * (w * y - z * x))))
    return roll, pitch


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--xml", default=DEFAULT_XML)
    ap.add_argument("--policy-dir", default=DEFAULT_POLICY_DIR)
    ap.add_argument("--seconds", type=float, default=5.0)
    args = ap.parse_args()

    sys.path.insert(0, REPO_MOTION_BOARD)
    from backend.policy_config import load_policy_config
    from backend.policy_engine import PolicyEngine, load_backend

    cfg = load_policy_config(args.policy_dir)
    backend = load_backend(cfg.package_path(cfg.policy_file), cfg.obs_dim,
                           cfg.policy_joint_count)
    engine = PolicyEngine(cfg, backend)
    print(f"policy loaded: {cfg.name}, obs={cfg.obs_dim}, act={cfg.policy_joint_count}, "
          f"rate={cfg.rate_hz} Hz")

    model = mujoco.MjModel.from_xml_path(args.xml)
    data = mujoco.MjData(model)
    hinge_addr = [int(model.jnt_qposadr[i]) for i in range(model.njnt)
                  if model.jnt_type[i] == mujoco.mjtJoint.mjJNT_HINGE]
    hinge_dof = [int(model.jnt_dofadr[i]) for i in range(model.njnt)
                 if model.jnt_type[i] == mujoco.mjtJoint.mjJNT_HINGE]
    n = len(hinge_addr)
    assert n == cfg.policy_joint_count, f"joint count mismatch: model {n} vs policy {cfg.policy_joint_count}"

    q_hold = np.array(cfg.prepare_joint_pos, dtype=float)
    kp = np.array(cfg.action_kp, dtype=float)
    kd = np.array(cfg.action_kd, dtype=float)
    ctrl_lo = model.actuator_ctrlrange[:, 0]
    ctrl_hi = model.actuator_ctrlrange[:, 1]

    # root height so feet touch z=0 in the prepare pose
    data.qpos[:] = 0.0
    data.qpos[3:7] = [1, 0, 0, 0]
    for a, v in zip(hinge_addr, q_hold):
        data.qpos[a] = v
    z0 = 0.5183  # from tools/check_model.py (computed below if check available)

    data.qpos[:] = 0.0
    data.qpos[3:7] = [1, 0, 0, 0]
    data.qpos[2] = z0
    for a, v in zip(hinge_addr, q_hold):
        data.qpos[a] = v
    mujoco.mj_forward(model, data)

    decimation = int(round(1.0 / (cfg.rate_hz * model.opt.timestep)))
    n_ticks = int(round(args.seconds * cfg.rate_hz))
    cmd = {"vx": 0.0, "vy": 0.0, "vyaw": 0.0}
    done = False
    for k in range(n_ticks):
        t = k / cfg.rate_hz
        q = np.array([data.qpos[a] for a in hinge_addr])
        dq = np.array([data.qvel[d] for d in hinge_dof])
        roll, pitch = quat_to_rpy(data.qpos[3:7])
        gyro = np.array(data.qvel[3:6], dtype=float)
        obs = engine.build_obs(q.tolist(), dq.tolist(), [roll, pitch, 0.0], gyro.tolist(), cmd)
        action = engine.step(obs)
        q_pol = np.array(engine.joint_targets(action), dtype=float)
        alpha = 1.0 if cfg.action_blend_in_s <= 0 else min(t / cfg.action_blend_in_s, 1.0)
        q_des = q_hold + alpha * (q_pol - q_hold)
        tau = np.clip(kp * (q_des - q) + kd * (0.0 - dq), ctrl_lo, ctrl_hi)
        data.ctrl[:] = tau
        for _ in range(decimation):
            mujoco.mj_step(model, data)
        if k % 25 == 0 or k == n_ticks - 1:
            r, p = quat_to_rpy(data.qpos[3:7])
            com = data.subtree_com[0]
            print(f"t={t:4.2f}s z={data.qpos[2]:.3f} com=({com[0]:+.3f},{com[1]:+.3f}) "
                  f"roll={r:+.3f} pitch={p:+.3f} |q-q_des|max={np.abs(q - q_des).max():.3f}")
        if abs(pitch) > 1.2 or abs(roll) > 1.2 or data.qpos[2] < 0.2:
            print(f"FELL at t={t:.2f}s")
            done = True
            break
    if not done:
        print("STABIL (policy stood for the full duration)")


if __name__ == "__main__":
    main()

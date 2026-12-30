#!/usr/bin/env python3
"""Offline tests for sim_core.py (no ROS required).

Run:
  python tests/test_sim_core.py            # mode machine + stand tests
  python tests/test_sim_core.py --policy   # + closed-loop Walk policy test
                                           #   (needs onnxruntime)

The closed-loop test replays the board's ARM + PLAY sequence against the
sim core: Damping -> Prepare (prime LowCmd) -> Custom (1 s interpolation,
prepare targets) -> policy (50 Hz, blend-in 0.5 s) and checks that the
virtual stand releases when the policy takes over and the robot keeps standing.
"""
import argparse
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import numpy as np  # noqa: E402
from sim_core import (K1Sim, MODE_DAMPING, MODE_PREPARE, MODE_CUSTOM,  # noqa: E402
                      MODE_WALKING, FALL_IS_READY, FALL_HAS_FALLEN, N_JOINTS,
                      DEFAULT_POLICY_JSON)

REPO_MOTION_BOARD = os.path.normpath(os.path.join(ROOT, "..", "..", "utils", "motion_board"))
POLICY_DIR = os.path.dirname(DEFAULT_POLICY_JSON)


def run_ticks(sim, ticks, q=None, kp=None, kd=None, tau=None, dt_control=0.02):
    """step 4 physics steps (20 ms) per control tick; optional constant LowCmd."""
    decimation = int(round(dt_control / sim.model.opt.timestep))
    if q is not None:
        sim.apply_low_cmd(q, np.zeros(N_JOINTS), tau if tau is not None else np.zeros(N_JOINTS),
                          kp, kd)
    for _ in range(ticks * decimation):
        sim.step()
    return sim.snapshot()


def test_mode_machine():
    sim = K1Sim(stand=True)
    s = sim.snapshot()
    assert s.mode == MODE_DAMPING and s.body_control == 1
    assert s.fall_down_state == FALL_IS_READY

    # Damping stays upright on the stand (robot hangs in the stand).
    s = run_ticks(sim, 25)  # 0.5 s
    assert s.fall_down_state == FALL_IS_READY and s.stand_active

    # Damping -> Custom is refused.
    ok, msg = sim.change_mode(MODE_CUSTOM)
    assert not ok and "refused" in msg, (ok, msg)

    # Damping -> Prepare accepted, body_control 2.
    ok, msg = sim.change_mode(MODE_PREPARE)
    assert ok, msg
    assert sim.get_status()["current_mode"] == MODE_PREPARE
    assert sim.get_status()["current_body_control"] == 2

    # Hold prepare via simulated board prime LowCmd (ignored for torque in Prepare).
    qp = sim.q_prepare
    kp = sim.kp_prepare
    kd = sim.kd_prepare
    s = run_ticks(sim, 25, q=qp, kp=kp, kd=kd)
    assert s.fall_down_state == FALL_IS_READY and s.stand_active
    assert s.mode == MODE_PREPARE

    # Prepare -> Custom accepted.
    ok, msg = sim.change_mode(MODE_CUSTOM)
    assert ok, msg
    assert sim.get_status()["current_mode"] == MODE_CUSTOM

    # 1 s interpolation with prepare targets: stand stays engaged.
    s = run_ticks(sim, 50, q=qp, kp=kp, kd=kd)
    assert s.stand_active, "stand must stay engaged during Custom interpolation"
    assert s.fall_down_state == FALL_IS_READY

    # After interpolation + margin (stand_hold_s) the stand releases (PLAYING).
    s = run_ticks(sim, 6, q=qp, kp=kp, kd=kd)  # 0.12 s more
    assert not s.stand_active, "stand must release after Custom interpolation (policy start)"
    # Damping on the (released) robot: limp.
    ok, _ = sim.change_mode(MODE_DAMPING)
    assert ok
    assert sim.get_status()["current_mode"] == MODE_DAMPING

    # Unknown mode refused.
    ok, _ = sim.change_mode(99)
    assert not ok

    print("PASS test_mode_machine")


def test_stand_off_fall():
    sim = K1Sim(stand=False)
    assert not sim.snapshot().stand_active
    ok, _ = sim.change_mode(MODE_PREPARE)
    assert ok
    decimation = int(round(0.02 / sim.model.opt.timestep))
    s = None
    for _ in range(100):  # 2 s PD hold, no stand -> tips forward (known)
        for _ in range(decimation * 5):  # check every 0.1 s
            sim.step()
        s = sim.snapshot()
        if s.fall_down_state == FALL_HAS_FALLEN:
            break
    assert s is not None and s.fall_down_state == FALL_HAS_FALLEN, (
        f"expected fall, got rpy={s.rpy} z={s.root_pos[2]:.3f}")
    ok, msg = sim.change_mode(MODE_CUSTOM)
    assert not ok and "not upright" in msg, (ok, msg)
    # Damping still accepted from fallen state.
    ok, _ = sim.change_mode(MODE_DAMPING)
    assert ok
    print(f"PASS test_stand_off_fall (pitch={s.rpy[1]:+.2f} after fall)")


def test_policy_closed_loop(seconds=4.0, vx=0.0):
    sys.path.insert(0, REPO_MOTION_BOARD)
    from backend.policy_config import load_policy_config
    from backend.policy_engine import PolicyEngine, load_backend

    cfg = load_policy_config(POLICY_DIR)
    backend = load_backend(cfg.package_path(cfg.policy_file), cfg.obs_dim,
                           cfg.policy_joint_count)
    engine = PolicyEngine(cfg, backend)

    sim = K1Sim(stand=True, policy_json_path=os.path.join(POLICY_DIR, "policy.json"))
    qp = np.asarray(cfg.prepare_joint_pos, dtype=float)

    # --- board ARM sequence ---
    assert sim.change_mode(MODE_PREPARE)[0]
    # board sends prime hold while PREPARING (ignored as torque, retained for Custom)
    q_prime = np.asarray(sim.snapshot().q, dtype=float)
    s = run_ticks(sim, 20, q=q_prime, kp=cfg.prepare_kp, kd=cfg.prepare_kd)
    assert s.stand_active and s.fall_down_state == FALL_IS_READY
    assert sim.change_mode(MODE_CUSTOM)[0]
    # 1 s interpolation from prime pose to policy prepare pose (both == prepare here)
    interp_ticks = int(round(cfg.prepare_interpolation_s * cfg.rate_hz))
    for k in range(interp_ticks):
        t = min((k + 1) / max(interp_ticks, 1), 1.0)
        q = q_prime + t * (qp - q_prime)
        s = run_ticks(sim, 1, q=q, kp=cfg.prepare_kp, kd=cfg.prepare_kd)
    assert s.stand_active, "stand released before policy"

    # --- PLAYING: policy at 50 Hz, actions blended in over action.blend_in_s ---
    n_ticks = int(round(seconds * cfg.rate_hz))
    cmd = {"vx": float(vx), "vy": 0.0, "vyaw": 0.0}
    released_at = None
    hold = qp
    for k in range(n_ticks):
        s = sim.snapshot()
        obs = engine.build_obs(s.q, s.dq, list(s.rpy), list(s.gyro), cmd)
        action = engine.step(obs)
        q_pol = np.asarray(engine.joint_targets(action), dtype=float)
        alpha = 1.0 if cfg.action_blend_in_s <= 0.0 else min(
            (k + 1) / (cfg.rate_hz * cfg.action_blend_in_s), 1.0)
        q_des = hold + alpha * (q_pol - hold)
        s = run_ticks(sim, 1, q=q_des, kp=cfg.action_kp, kd=cfg.action_kd,
                      tau=cfg.action_tau_ff)
        if released_at is None and not s.stand_active:
            released_at = (k + 1) / cfg.rate_hz

    assert released_at is not None, "stand never released after Custom interpolation"
    assert released_at < 0.5, f"stand released too late: {released_at:.2f} s"
    assert s.fall_down_state == FALL_IS_READY, f"robot fell: rpy={s.rpy} z={s.root_pos[2]:.3f}"
    assert abs(s.rpy[0]) < 0.25 and abs(s.rpy[1]) < 0.25, f"not stable: rpy={s.rpy}"
    assert s.root_pos[2] > 0.35, f"too low: z={s.root_pos[2]:.3f}"
    print(f"PASS test_policy_closed_loop: stand released at {released_at:.2f} s, "
          f"rpy=({s.rpy[0]:+.3f},{s.rpy[1]:+.3f},{s.rpy[2]:+.3f}), "
          f"root=({s.root_pos[0]:+.3f},{s.root_pos[1]:+.3f},{s.root_pos[2]:.3f}), "
          f"z_cmd={s.root_pos[0]:+.2f} m at vx={vx}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--policy", action="store_true", help="run closed-loop ONNX policy test")
    ap.add_argument("--seconds", type=float, default=4.0)
    ap.add_argument("--vx", type=float, default=0.0)
    args = ap.parse_args()
    test_mode_machine()
    test_stand_off_fall()
    if args.policy:
        test_policy_closed_loop(seconds=args.seconds, vx=args.vx)
    else:
        print("SKIP test_policy_closed_loop (pass --policy to run)")


if __name__ == "__main__":
    main()

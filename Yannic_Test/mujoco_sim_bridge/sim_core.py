#!/usr/bin/env python3
"""MuJoCo simulation core for the Booster K1 sim-firmware bridge.

Pure Python/MuJoCo, NO ROS dependency. `sim_board_node.py` wraps this class
and maps it to the /low_state, /joint_ctrl, /fall_down and /LocoApiTopic*
interfaces described in `sim_interface_spec.md`.

Physics: 200 Hz (`timestep=0.005`), torques updated before every mj_step.
The board sends /joint_ctrl at 50 Hz (policy rate) in Custom mode.

Modes (vendor ChangeMode numbers):
  0 kDamping  - no motor torque (joint damping/friction only)
  1 kPrepare  - hold the Walk prepare pose with prepare kp/kd
  2 kWalking  - hold the last /joint_ctrl target (board's safe-exit mode)
  3 kCustom   - apply /joint_ctrl PD: tau = kp*(q_cmd-q) + kd*(dq_cmd-dq) + tau_ff
  4 kSoccer   - stub: same as kPrepare (not used by the board)

Virtual test stand: the board is only allowed to ARM with `--stand-secured`
(the real K1 hangs in a stand). The model carries an inactive `<weld
name="stand_weld">` that pins the trunk to its initial upright pose. While
the stand is engaged the robot cannot tip over during the Prepare phase /
Custom interpolation (plain joint PD on a biped tips forward in ~1 s in this
model). In Damping on the stand the prepare pose is held with prepare PD too,
so the board's captured prime pose equals the prepare pose. In Custom the
stand releases after `stand_hold_s` (board interpolation time + margin), i.e.
right when the RL policy starts blending in. `stand=False` disables this for
fall-on-purpose tests.
"""
from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import mujoco
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_MODEL = os.path.join(HERE, "model", "k1_mujoco.xml")
DEFAULT_POLICY_JSON = os.path.normpath(os.path.join(
    HERE, "..", "..", "utils", "motion_board", "policies", "Walk", "policy.json"))

N_JOINTS = 22

# ChangeMode values (Booster Loco API)
MODE_DAMPING = 0
MODE_PREPARE = 1
MODE_WALKING = 2
MODE_CUSTOM = 3
MODE_SOCCER = 4
MODE_NAMES = {
    MODE_DAMPING: "kDamping",
    MODE_PREPARE: "kPrepare",
    MODE_WALKING: "kWalking",
    MODE_CUSTOM: "kCustom",
    MODE_SOCCER: "kSoccer",
}
VALID_MODES = tuple(MODE_NAMES.keys())

# GetStatus.current_body_control values. Probed on the real K1:
#   Damping -> 1 (kDamping controller active), Prepare -> 2 (board waits for
#   this), Custom -> vendor source does not expose a stable value (board only
#   checks current_mode==3 there; 6 matches the board's kCustom comment).
BODY_CONTROL_BY_MODE = {
    MODE_DAMPING: 1,
    MODE_PREPARE: 2,
    MODE_WALKING: 3,
    MODE_CUSTOM: 6,
    MODE_SOCCER: 6,
}

# /fall_down states (FallDownState.msg)
FALL_IS_READY = 0
FALL_IS_FALLING = 1
FALL_HAS_FALLEN = 2
FALL_IS_GETTING_UP = 3

GRAVITY = 9.81


def quat_to_rpy(q) -> Tuple[float, float, float]:
    """MuJoCo wxyz quaternion -> (roll, pitch, yaw) ZYX Euler (rad)."""
    w, x, y, z = (float(v) for v in q)
    roll = math.atan2(2.0 * (w * x + y * z), 1.0 - 2.0 * (x * x + y * y))
    sinp = max(-1.0, min(1.0, 2.0 * (w * y - z * x)))
    pitch = math.asin(sinp)
    yaw = math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z))
    return roll, pitch, yaw


@dataclass
class SimSnapshot:
    """Everything the ROS layer needs for one /low_state message."""
    time_s: float
    mode: int
    body_control: int
    fall_down_state: int
    rpy: Tuple[float, float, float]
    gyro: Tuple[float, float, float]
    acc: Tuple[float, float, float]
    q: List[float]
    dq: List[float]
    tau_est: List[float]
    root_pos: Tuple[float, float, float]
    stand_active: bool


class K1Sim:
    def __init__(self,
                 model_path: str = DEFAULT_MODEL,
                 policy_json_path: str = DEFAULT_POLICY_JSON,
                 stand: bool = True,
                 temperature_c: int = 30,
                 stand_hold_s: Optional[float] = None,
                 fall_ready_rad: float = 0.6,
                 fall_ready_min_z: float = 0.25,
                 entry_upright_rad: float = 0.5):
        with open(policy_json_path, encoding="utf-8") as f:
            policy = json.load(f)
        prep = policy["prepare_state"]
        self.q_prepare = np.asarray(prep["joint_pos"], dtype=float)
        self.kp_prepare = np.asarray(prep["kp"], dtype=float)
        self.kd_prepare = np.asarray(prep["kd"], dtype=float)
        if stand_hold_s is None:
            # Board transitions Custom -> PLAYING after prepare interpolation.
            stand_hold_s = float(prep.get("interpolation_s", 1.0)) + 0.05
        self.stand_hold_s = float(stand_hold_s)
        if not (len(self.q_prepare) == len(self.kp_prepare)
                == len(self.kd_prepare) == N_JOINTS):
            raise ValueError("policy.json prepare_state does not have 22 entries")

        self.model = mujoco.MjModel.from_xml_path(model_path)
        self.data = mujoco.MjData(self.model)
        if self.model.nu != N_JOINTS:
            raise ValueError(f"expected {N_JOINTS} actuators, model has {self.model.nu}")

        # Joint order: hinge joints in model/actuator order == JointIndexK1.
        self.qpos_adr = [int(self.model.jnt_qposadr[i])
                         for i in range(self.model.njnt)
                         if self.model.jnt_type[i] == mujoco.mjtJoint.mjJNT_HINGE]
        self.dof_adr = [int(self.model.jnt_dofadr[i])
                        for i in range(self.model.njnt)
                        if self.model.jnt_type[i] == mujoco.mjtJoint.mjJNT_HINGE]
        if len(self.qpos_adr) != N_JOINTS:
            raise ValueError(f"expected {N_JOINTS} hinge joints, got {len(self.qpos_adr)}")
        # actuator i must drive hinge i (generated by tools/urdf_to_mjcf.py)
        self.ctrl_lo = np.asarray(self.model.actuator_ctrlrange[:, 0], dtype=float)
        self.ctrl_hi = np.asarray(self.model.actuator_ctrlrange[:, 1], dtype=float)

        self.temperature_c = int(temperature_c)
        self.stand_requested = bool(stand)
        self.trunk_body_id = int(mujoco.mj_name2id(
            self.model, mujoco.mjtObj.mjOBJ_BODY, "trunk"))
        self.stand_eq_id = int(mujoco.mj_name2id(
            self.model, mujoco.mjtObj.mjOBJ_EQUALITY, "stand_weld"))
        if self.stand_requested and self.stand_eq_id < 0:
            raise ValueError("model has no 'stand_weld' equality (regenerate with "
                             "tools/urdf_to_mjcf.py) — or run with --no-stand")

        self.fall_ready_rad = float(fall_ready_rad)
        self.fall_ready_min_z = float(fall_ready_min_z)
        self.entry_upright_rad = float(entry_upright_rad)

        # Root pose of the compiled model (trunk at 0,0,0.5183 upright).
        self.root_qpos0 = np.asarray(self.model.qpos0[0:7], dtype=float).copy()

        # Runtime state (initialised by reset)
        self.mode = MODE_DAMPING
        self._stand_released = False
        self._stand_active = False
        self._custom_entered_time = 0.0
        self._cmd_received = False
        self._cmd_q = self.q_prepare.copy()
        self._cmd_dq = np.zeros(N_JOINTS)
        self._cmd_tau = np.zeros(N_JOINTS)
        self._cmd_kp = self.kp_prepare.copy()
        self._cmd_kd = self.kd_prepare.copy()
        self._last_tau = np.zeros(N_JOINTS)
        self._push_force = np.zeros(3)
        self._push_until = 0.0
        self.reset()

    # ------------------------------------------------------------------ setup

    def reset(self) -> None:
        """Reset robot to the prepare pose, upright, in Damping mode."""
        mujoco.mj_resetData(self.model, self.data)
        self.data.qpos[:] = 0.0
        self.data.qpos[0:7] = self.root_qpos0
        for adr, q in zip(self.qpos_adr, self.q_prepare):
            self.data.qpos[adr] = q
        self.data.qvel[:] = 0.0
        self.data.ctrl[:] = 0.0
        self.data.xfrc_applied[:] = 0.0
        self._push_force = np.zeros(3)
        self._push_until = 0.0
        self.mode = MODE_DAMPING
        self._stand_released = False
        self._custom_entered_time = 0.0
        self._cmd_received = False
        self._cmd_q = self.q_prepare.copy()
        self._cmd_dq = np.zeros(N_JOINTS)
        self._cmd_tau = np.zeros(N_JOINTS)
        self._cmd_kp = self.kp_prepare.copy()
        self._cmd_kd = self.kd_prepare.copy()
        self._last_tau = np.zeros(N_JOINTS)
        self._apply_stand()
        mujoco.mj_forward(self.model, self.data)

    # ------------------------------------------------------------------- modes

    @property
    def body_control(self) -> int:
        return BODY_CONTROL_BY_MODE.get(int(self.mode), 0)

    def get_status(self) -> dict:
        return {
            "current_mode": int(self.mode),
            "current_body_control": int(self.body_control),
            "current_actions": [],
        }

    def _rpy(self) -> Tuple[float, float, float]:
        return quat_to_rpy(self.data.qpos[3:7])

    def _is_upright_for_entry(self) -> bool:
        roll, pitch, _ = self._rpy()
        return (abs(roll) <= self.entry_upright_rad
                and abs(pitch) <= self.entry_upright_rad
                and float(self.data.qpos[2]) >= self.fall_ready_min_z)

    def _apply_stand(self) -> None:
        self._stand_active = bool(self.stand_requested and not self._stand_released)
        if self.stand_eq_id >= 0:
            self.data.eq_active[self.stand_eq_id] = bool(self._stand_active)

    def change_mode(self, mode) -> Tuple[bool, str]:
        """ChangeMode(2000). Returns (ok, message); ok maps to header status 0."""
        try:
            mode = int(mode)
        except (TypeError, ValueError):
            return False, f"invalid mode {mode!r}"
        if mode not in VALID_MODES:
            return False, f"unknown mode {mode}"
        if mode == self.mode:
            return True, "already in mode"

        if mode == MODE_DAMPING:
            # Always accepted (reliable safety exit path).
            self.mode = MODE_DAMPING
            self._apply_stand()
            return True, ""

        if not self._is_upright_for_entry():
            roll, pitch, _ = self._rpy()
            return False, (f"robot not upright (roll={roll:+.2f}, pitch={pitch:+.2f}, "
                           f"z={float(self.data.qpos[2]):.2f})")

        if mode == MODE_CUSTOM:
            if self.mode not in (MODE_PREPARE, MODE_WALKING):
                return False, (f"kCustom refused from {MODE_NAMES.get(self.mode, self.mode)} "
                               "(legal path: kDamping -> kPrepare -> kCustom)")
            self.mode = MODE_CUSTOM
            self._custom_entered_time = float(self.data.time)
            self._apply_stand()
            return True, ""

        # kPrepare / kWalking / kSoccer
        self.mode = mode
        self._apply_stand()
        return True, ""

    # ----------------------------------------------------------------- command

    def apply_low_cmd(self, q: Sequence[float], dq: Sequence[float],
                      tau: Sequence[float], kp: Sequence[float],
                      kd: Sequence[float]) -> bool:
        """Store the latest /joint_ctrl (LowCmd, CMD_TYPE_SERIAL) arrays."""
        q = np.asarray(q, dtype=float).reshape(-1)
        dq = np.asarray(dq, dtype=float).reshape(-1)
        tau = np.asarray(tau, dtype=float).reshape(-1)
        kp = np.asarray(kp, dtype=float).reshape(-1)
        kd = np.asarray(kd, dtype=float).reshape(-1)
        if not (len(q) == len(dq) == len(tau) == len(kp) == len(kd) == N_JOINTS):
            return False
        if not (np.all(np.isfinite(q)) and np.all(np.isfinite(dq))
                and np.all(np.isfinite(tau)) and np.all(np.isfinite(kp))
                and np.all(np.isfinite(kd))):
            return False
        self._cmd_q = q
        self._cmd_dq = dq
        self._cmd_tau = tau
        self._cmd_kp = kp
        self._cmd_kd = kd
        self._cmd_received = True
        return True

    # ----------------------------------------------------------------- physics

    def _pd(self, q, dq, q_des, dq_des, kp, kd) -> np.ndarray:
        return kp * (q_des - q) + kd * (dq_des - dq)

    def _compute_torque(self) -> np.ndarray:
        q = np.asarray(self.data.qpos[self.qpos_adr], dtype=float)
        dq = np.asarray(self.data.qvel[self.dof_adr], dtype=float)

        if self.mode == MODE_DAMPING:
            if self._stand_active:
                # On the stand the robot hangs in prepare pose (keeps the
                # board's captured prime pose == prepare pose).
                tau = self._pd(q, dq, self.q_prepare, np.zeros(N_JOINTS),
                               self.kp_prepare, self.kd_prepare)
            else:
                tau = np.zeros(N_JOINTS)
        elif self.mode in (MODE_PREPARE, MODE_SOCCER):
            tau = self._pd(q, dq, self.q_prepare, np.zeros(N_JOINTS),
                           self.kp_prepare, self.kd_prepare)
        else:  # MODE_CUSTOM / MODE_WALKING
            if self._cmd_received:
                if (self.mode == MODE_CUSTOM and self._stand_active
                        and (float(self.data.time) - self._custom_entered_time)
                        >= self.stand_hold_s):
                    # Custom interpolation is over; the board is in PLAYING
                    # and the policy takes over -> let go of the stand.
                    self._stand_released = True
                    self._apply_stand()
                tau = self._pd(q, dq, self._cmd_q, self._cmd_dq,
                               self._cmd_kp, self._cmd_kd) + self._cmd_tau
            else:
                tau = self._pd(q, dq, self.q_prepare, np.zeros(N_JOINTS),
                               self.kp_prepare, self.kd_prepare)

        tau = np.nan_to_num(tau, nan=0.0, posinf=0.0, neginf=0.0)
        return np.clip(tau, self.ctrl_lo, self.ctrl_hi)

    def apply_push(self, fx: float, fy: float = 0.0, fz: float = 0.0,
                   duration_s: float = 0.25) -> None:
        """Sim-only disturbance: horizontal force (N) on the trunk for a
        short window. Used by the `/sim/push` test service to provoke a fall
        while the policy is balancing (fall-detection test)."""
        self._push_force = np.array([float(fx), float(fy), float(fz)])
        self._push_until = float(self.data.time) + max(float(duration_s), 0.0)

    def step(self) -> None:
        """Advance one physics step (timestep = 0.005 s = 200 Hz)."""
        tau = self._compute_torque()
        self._last_tau = tau
        self.data.ctrl[:] = tau
        if self.trunk_body_id >= 0:
            if float(self.data.time) < self._push_until:
                self.data.xfrc_applied[self.trunk_body_id, 0:3] = self._push_force
            else:
                self.data.xfrc_applied[self.trunk_body_id, 0:3] = 0.0
        mujoco.mj_step(self.model, self.data)

    # ---------------------------------------------------------------- snapshot

    def fall_down_state(self) -> int:
        roll, pitch, _ = self._rpy()
        z = float(self.data.qpos[2])
        if (abs(roll) <= self.fall_ready_rad and abs(pitch) <= self.fall_ready_rad
                and z >= self.fall_ready_min_z):
            return FALL_IS_READY
        return FALL_HAS_FALLEN

    def snapshot(self) -> SimSnapshot:
        roll, pitch, yaw = self._rpy()
        q = np.asarray(self.data.qpos[self.qpos_adr], dtype=float)
        dq = np.asarray(self.data.qvel[self.dof_adr], dtype=float)
        # Free-joint angular velocity is already expressed in the trunk/body frame.
        gyro = np.asarray(self.data.qvel[3:6], dtype=float)
        # Accelerometer: world +z (gravity reaction) projected into body frame,
        # i.e. R^T * [0, 0, 9.81]; upright -> [0, 0, +9.81] (matches Dennis' sample).
        acc = np.array([
            -GRAVITY * math.sin(pitch),
            GRAVITY * math.sin(roll) * math.cos(pitch),
            GRAVITY * math.cos(roll) * math.cos(pitch),
        ])
        return SimSnapshot(
            time_s=float(self.data.time),
            mode=int(self.mode),
            body_control=int(self.body_control),
            fall_down_state=self.fall_down_state(),
            rpy=(float(roll), float(pitch), float(yaw)),
            gyro=(float(gyro[0]), float(gyro[1]), float(gyro[2])),
            acc=(float(acc[0]), float(acc[1]), float(acc[2])),
            q=[float(v) for v in q],
            dq=[float(v) for v in dq],
            tau_est=[float(v) for v in self._last_tau],
            root_pos=(float(self.data.qpos[0]), float(self.data.qpos[1]),
                      float(self.data.qpos[2])),
            stand_active=bool(self._stand_active),
        )

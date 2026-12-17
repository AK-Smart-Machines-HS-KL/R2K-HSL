#!/usr/bin/env python3
"""WASD keyboard controller for the Booster K1 humanoid in MuJoCo.

Modes
-----
HOVER-ASSIST (default):
    The 22 joints are position-controlled (legs held straight), while the
    floating base is moved by an external wrench (data.xfrc_applied) that
    stabilises height and orientation and tracks the desired planar velocity.
    The robot glides ~3 cm above the floor and can be driven with W/A/S/D.
    This is NOT physically walking - it is an assist/hover mode for driving
    the robot around the scene, testing poses/head motion, camera, etc.

FREE PHYSICS (toggle with F):
    External wrench is switched off; gravity and contacts act on the robot.
    It stands on its legs (position servos hold the stand pose). WASD does
    not produce locomotion in this mode.

Keys (press once - keys latch, no key-hold needed)
--------------------------------------------------
    W / S        forward / backward
    A / D        turn left / right
    Q            stop turning (keep driving straight)
    SPACE        full stop
    [ / ]        slower / faster
    F            toggle hover-assist <-> free physics
    R            reset to stand keyframe
    LEFT/RIGHT   head yaw   (steps of 0.15 rad)
    UP/DOWN      head pitch (steps of 0.15 rad)
    N            head shake on/off
    Y            nod on/off
    C            center head, stop shake/nod
    H            print this help
    P            print current state

Run (WSL):  python3 k1_wasd.py [--xml k1_wasd.xml] [--free] [--speed 0.6]
"""
from __future__ import annotations

import argparse
import math
import time
from pathlib import Path

import mujoco
import mujoco.viewer
import numpy as np

HERE = Path(__file__).resolve().parent
DEFAULT_XML = HERE / "k1_wasd.xml"

# GLFW key codes (layout-independent for letters/digits)
K_SPACE = 32
K_A, K_C, K_D, K_E, K_F, K_H, K_N, K_P, K_Q, K_R, K_S, K_W, K_Y = (
    65, 67, 68, 69, 70, 72, 78, 80, 81, 82, 83, 87, 89)
K_LEFT, K_RIGHT = 263, 262
K_DOWN, K_UP = 264, 265
K_LBRACKET, K_RBRACKET = 91, 93

HELP_TEXT = __doc__

# ---- tuning -----------------------------------------------------------------
HOVER_HEIGHT = 0.03    # m above the stand pose (feet ~3 cm off the floor)
KV_XY = 3.0            # 1/s   planar velocity tracking gain
KZ_P, KZ_D = 25.0, 8.0  # 1/s^2, 1/s  height PD
KP_ANG, KD_ANG = 30.0, 10.0  # 1/s^2, 1/s  orientation PD (inertia-scaled)
I_EST = 0.6            # kg*m^2 rough trunk inertia estimate
MAX_FORCE_XY = 400.0   # N
MAX_TORQUE = 120.0     # N*m
SPEED_MIN, SPEED_MAX, SPEED_STEP = 0.1, 2.0, 0.1
TURN_RATE = 1.0        # rad/s
HEAD_STEP = 0.15       # rad per key press


def _clamp(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else hi if x > hi else x


class WasdController:
    def __init__(self, model: mujoco.MjModel, data: mujoco.MjData,
                 assist: bool = True, speed: float = 0.6):
        self.m = model
        self.d = data
        self.trunk_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, "trunk")
        if self.trunk_id < 0:
            raise RuntimeError("body 'trunk' not found in model")
        self.mass = float(model.body_mass[1:].sum())
        self.g = float(abs(model.opt.gravity[2]))

        self.assist = assist
        self.speed = _clamp(speed, SPEED_MIN, SPEED_MAX)
        self.vx_dir = 0.0      # -1, 0, +1  (latched)
        self.wz_dir = 0.0      # -1, 0, +1  (latched, +1 = left/CCW)
        self.yaw_des = 0.0     # rad
        self._resync_yaw = False
        self.reset_requested = False

        # head
        self.head_yaw = 0.0
        self.head_pitch = 0.0
        self.shake = False
        self.nod = False
        self.act_yaw = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_ACTUATOR, "m_aahead_yaw_joint")
        self.act_pitch = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_ACTUATOR, "m_aahead_pitch_joint")
        self.yaw_range = tuple(model.actuator_ctrlrange[self.act_yaw])
        self.pitch_range = tuple(model.actuator_ctrlrange[self.act_pitch])

        # stand keyframe gives the exact floor-contact height
        if model.nkey > 0:
            self.z_stand = float(model.key_qpos[0][2])
        else:
            self.z_stand = float(data.qpos[2])

        # log latency-free state
        self.vel6 = np.zeros(6)
        self._qerr = np.zeros(4)
        self._axisangle = np.zeros(3)
        self._qd = np.zeros(4)
        self._qconj = np.zeros(4)
        self._qcur = np.zeros(4)

    # ---- helpers ---------------------------------------------------------
    def current_yaw(self) -> float:
        r = self.d.xmat[self.trunk_id].reshape(3, 3)
        return math.atan2(r[1, 0], r[0, 0])

    def reset(self) -> None:
        mujoco.mj_resetDataKeyframe(self.m, self.d, 0)
        self.d.ctrl[:] = 0.0
        self.d.xfrc_applied[:] = 0.0
        mujoco.mj_forward(self.m, self.d)
        self.vx_dir = 0.0
        self.wz_dir = 0.0
        self.yaw_des = 0.0
        self.head_yaw = 0.0
        self.head_pitch = 0.0
        self.shake = False
        self.nod = False
        self._resync_yaw = False

    def print_state(self) -> None:
        p = self.d.qpos[0:3]
        mode = "HOVER-ASSIST" if self.assist else "FREE-PHYSICS"
        print(
            f"[{mode}] pos=({p[0]:+.2f}, {p[1]:+.2f}, {p[2]:.3f}) "
            f"yaw={math.degrees(self.current_yaw()):+6.1f} deg  speed={self.speed:.1f} m/s  "
            f"vx_dir={self.vx_dir:+.0f} wz_dir={self.wz_dir:+.0f} "
            f"head=({self.head_yaw:+.2f},{self.head_pitch:+.2f}) shake={self.shake} nod={self.nod}"
        )

    # ---- key handling (called from the viewer thread on key press) ------
    def handle_key(self, key: int) -> None:
        if key == K_W:
            self.vx_dir = 1.0
        elif key == K_S:
            self.vx_dir = -1.0
        elif key == K_A:
            self.wz_dir = 1.0
        elif key == K_D:
            self.wz_dir = -1.0
        elif key == K_Q:
            self.wz_dir = 0.0
        elif key == K_SPACE:
            self.vx_dir = 0.0
            self.wz_dir = 0.0
        elif key == K_LBRACKET:
            self.speed = max(SPEED_MIN, round(self.speed - SPEED_STEP, 2))
        elif key == K_RBRACKET:
            self.speed = min(SPEED_MAX, round(self.speed + SPEED_STEP, 2))
        elif key == K_F:
            self.assist = not self.assist
            self._resync_yaw = True
            print(f"mode -> {'HOVER-ASSIST' if self.assist else 'FREE-PHYSICS'}")
        elif key == K_R:
            self.reset_requested = True
            print("reset requested")
        elif key == K_LEFT:
            self.head_yaw = _clamp(self.head_yaw + HEAD_STEP, *self.yaw_range)
        elif key == K_RIGHT:
            self.head_yaw = _clamp(self.head_yaw - HEAD_STEP, *self.yaw_range)
        elif key == K_UP:
            self.head_pitch = _clamp(self.head_pitch + HEAD_STEP, *self.pitch_range)
        elif key == K_DOWN:
            self.head_pitch = _clamp(self.head_pitch - HEAD_STEP, *self.pitch_range)
        elif key == K_N:
            self.shake = not self.shake
            print(f"head shake -> {self.shake}")
        elif key == K_Y:
            self.nod = not self.nod
            print(f"nod -> {self.nod}")
        elif key == K_C:
            self.head_yaw = 0.0
            self.head_pitch = 0.0
            self.shake = False
            self.nod = False
        elif key == K_H:
            print(HELP_TEXT)
        elif key == K_P:
            self.print_state()

    # ---- per-step control ------------------------------------------------
    def apply(self, dt: float) -> None:
        d = self.d
        m = self.m
        t = d.time

        # Head position targets (position actuators), plus optional shake/nod sweeps
        yaw_t = self.head_yaw + (0.65 * math.sin(2.0 * math.pi * 3.0 * t) if self.shake else 0.0)
        pitch_t = self.head_pitch + (0.25 * math.sin(2.0 * math.pi * 2.0 * t) if self.nod else 0.0)
        d.ctrl[self.act_yaw] = _clamp(yaw_t, *self.yaw_range)
        d.ctrl[self.act_pitch] = _clamp(pitch_t, *self.pitch_range)

        if not self.assist:
            d.xfrc_applied[:] = 0.0
            return

        if self._resync_yaw:
            self.yaw_des = self.current_yaw()
            self._resync_yaw = False

        self.yaw_des += self.wz_dir * TURN_RATE * dt

        # Orientation error / yaw heading from trunk quaternion
        q = d.qpos[3:7]
        # desired quaternion: pure yaw around world z (w,x,y,z)
        half = 0.5 * self.yaw_des
        self._qd[:] = (math.cos(half), 0.0, 0.0, math.sin(half))
        # q_err = q_des * conj(q_cur)   (rotation taking current to desired, world frame)
        self._qcur[:] = q
        self._qconj[:] = (q[0], -q[1], -q[2], -q[3])
        mujoco.mju_mulQuat(self._qerr, self._qd, self._qconj)
        if self._qerr[0] < 0.0:
            self._qerr *= -1.0
        self._axisangle[:] = 0.0
        mujoco.mju_quat2Vel(self._axisangle, self._qerr, 1.0)  # world rotvec error

        # Global linear/angular velocity of trunk
        mujoco.mj_objectVelocity(m, d, mujoco.mjtObj.mjOBJ_BODY, self.trunk_id, self.vel6, 0)
        omega = self.vel6[:3]
        vlin = self.vel6[3:6]

        # Planar velocity tracking
        cy, sy = math.cos(self.yaw_des), math.sin(self.yaw_des)
        vdx = cy * self.vx_dir * self.speed
        vdy = sy * self.vx_dir * self.speed
        fx = self.mass * KV_XY * (vdx - vlin[0])
        fy = self.mass * KV_XY * (vdy - vlin[1])
        fn = math.hypot(fx, fy)
        if fn > MAX_FORCE_XY:
            fx *= MAX_FORCE_XY / fn
            fy *= MAX_FORCE_XY / fn

        # Height hold (gravity compensation + PD to z_des)
        z_des = self.z_stand + HOVER_HEIGHT
        fz = self.mass * (self.g + KZ_P * (z_des - d.qpos[2]) - KZ_D * vlin[2])
        fz = _clamp(fz, 0.0, 4.0 * self.mass * self.g)

        # Orientation PD (world-frame torque); feedforward the commanded yaw rate
        wz_des = self.wz_dir * TURN_RATE
        tx = I_EST * (KP_ANG * self._axisangle[0] - KD_ANG * omega[0])
        ty = I_EST * (KP_ANG * self._axisangle[1] - KD_ANG * omega[1])
        tz = I_EST * (KP_ANG * self._axisangle[2] + KD_ANG * (wz_des - omega[2]))
        tz = _clamp(tz, -MAX_TORQUE, MAX_TORQUE)
        tx = _clamp(tx, -MAX_TORQUE, MAX_TORQUE)
        ty = _clamp(ty, -MAX_TORQUE, MAX_TORQUE)

        d.xfrc_applied[self.trunk_id, 0] = fx
        d.xfrc_applied[self.trunk_id, 1] = fy
        d.xfrc_applied[self.trunk_id, 2] = fz
        d.xfrc_applied[self.trunk_id, 3] = tx
        d.xfrc_applied[self.trunk_id, 4] = ty
        d.xfrc_applied[self.trunk_id, 5] = tz


def run(xml_path: Path, assist: bool, speed: float) -> None:
    model = mujoco.MjModel.from_xml_path(str(xml_path))
    data = mujoco.MjData(model)
    mujoco.mj_resetDataKeyframe(model, data, 0)
    ctrl = WasdController(model, data, assist=assist, speed=speed)

    print(HELP_TEXT)
    print(f"loaded {xml_path}: nq={model.nq} nv={model.nv} nu={model.nu} "
          f"mass={ctrl.mass:.2f} kg z_stand={ctrl.z_stand:.4f} m")

    with mujoco.viewer.launch_passive(model, data, key_callback=ctrl.handle_key) as viewer:
        viewer.cam.type = mujoco.mjtCamera.mjCAMERA_TRACKING
        viewer.cam.trackbodyid = ctrl.trunk_id
        viewer.cam.distance = 3.2
        viewer.cam.azimuth = 135.0
        viewer.cam.elevation = -18.0

        dt = float(model.opt.timestep)
        sim0 = float(data.time)
        wall0 = time.perf_counter()
        last_sync = 0.0

        while viewer.is_running():
            if ctrl.reset_requested:
                ctrl.reset_requested = False
                ctrl.reset()
                sim0 = float(data.time)
                wall0 = time.perf_counter()

            now = time.perf_counter()
            target = sim0 + (now - wall0)
            steps = 0
            while data.time + 1e-9 < target and steps < 40:
                ctrl.apply(dt)
                mujoco.mj_step(model, data)
                steps += 1

            if steps == 0:
                time.sleep(0.0005)

            if now - last_sync >= 1.0 / 60.0:
                viewer.sync()
                last_sync = now


def main() -> None:
    ap = argparse.ArgumentParser(description="WASD controller for K1 in MuJoCo")
    ap.add_argument("--xml", type=Path, default=DEFAULT_XML, help="MJCF path (default: k1_wasd.xml)")
    ap.add_argument("--free", action="store_true", help="start in FREE PHYSICS mode (no assist wrench)")
    ap.add_argument("--speed", type=float, default=0.6, help="initial speed in m/s (default 0.6)")
    args = ap.parse_args()
    if not args.xml.exists():
        raise SystemExit(f"MJCF not found: {args.xml}\nRun 'python3 build_k1.py' first.")
    run(args.xml, assist=not args.free, speed=args.speed)


if __name__ == "__main__":
    main()

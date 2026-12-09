"""Policy inference engine: TorchScript/ONNX backends, obs builder, action processing.

Imports torch/onnxruntime lazily so the pure-logic parts stay testable without
the ML stack (the laptop test env has numpy only).
"""
import math

import numpy as np

from .policy_config import CMD_NAMES


def _projected_gravity(roll_rad, pitch_rad):
    """Gravity direction in body frame from roll/pitch (yaw-independent)."""
    cr, sr = math.cos(roll_rad), math.sin(roll_rad)
    cp, sp = math.cos(pitch_rad), math.sin(pitch_rad)
    return np.array([-sp, sr * cp, cr * cp], dtype=np.float32)


class TorchScriptBackend:
    def __init__(self, model_path, obs_dim, act_dim):
        import torch
        self.torch = torch
        self.model = torch.jit.load(model_path, map_location="cpu")
        self.model.eval()
        probe_in = torch.zeros(1, obs_dim, dtype=torch.float32)
        with torch.no_grad():
            out = self.model(probe_in).cpu().numpy()
        self.act_dim = out.shape[-1]
        _check_act_dim(self.act_dim, act_dim)

    def infer(self, obs):
        t = self.torch.from_numpy(obs.astype(np.float32)).unsqueeze(0)
        with self.torch.no_grad():
            out = self.model(t)
        if isinstance(out, tuple):
            out = out[0]
        return out.cpu().numpy().flatten().astype(np.float32)


class OnnxBackend:
    def __init__(self, model_path, obs_dim, act_dim):
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1
        # CPU execution provider pinned: deterministic latency for a small MLP
        self.session = ort.InferenceSession(model_path, opts, providers=["CPUExecutionProvider"])
        in_shape = self.session.get_inputs()[0].shape
        if isinstance(in_shape[-1], int):
            _check_obs_dim(in_shape[-1], obs_dim)
        out = self.session.run(None, {self.session.get_inputs()[0].name:
                                      np.zeros((1, obs_dim), dtype=np.float32)})[0]
        self.act_dim = out.shape[-1]
        _check_act_dim(self.act_dim, act_dim)

    def infer(self, obs):
        feed = obs.astype(np.float32).reshape(1, -1)
        out = self.session.run(None, {self.session.get_inputs()[0].name: feed})[0]
        return out.flatten().astype(np.float32)


def _check_obs_dim(dim, expected):
    if dim != expected:
        raise ValueError(f"policy expects obs dim {dim}, config assembles {expected}")


def _check_act_dim(dim, expected):
    if dim != expected:
        raise ValueError(f"policy outputs {dim} actions, config declares {expected} policy joints")


def load_backend(policy_path, obs_dim, act_dim):
    if policy_path.endswith((".onnx",)):
        return OnnxBackend(policy_path, obs_dim, act_dim)
    if policy_path.endswith((".pt", ".jit", ".torchscript")):
        return TorchScriptBackend(policy_path, obs_dim, act_dim)
    raise ValueError(f"unsupported policy file suffix: {policy_path}")


CMD_RAMP_ACCEL = 1.2
CMD_RAMP_DECEL = 2.5

REMOTE_RAMP_ACCEL = 2.0
REMOTE_RAMP_DECEL = 2.5
REMOTE_STICK_DEADZONE = 0.1
REMOTE_VY_SIGN = -1.0
REMOTE_VYAW_SIGN = -1.0

# Vendor K1 joystick mapping (docs.booster.tech product-manual/k1/basic-
# operations/joystick-control): every face button A/B/X/Y is a firmware skill
# (Shake Hand/Wave/Ultraman/Respect), L2+Start=PREP, L2+Back=DAMP, R2+A=WALK,
# L2/R2/L/R combos are agent/soccer/dance skills. The vendor NEVER uses
# stick clicks (ls/rs) nor bare start/back nor R2+Start — that is where the
# board lives (chosen by user 2026-12-03: ARM = R2+Start).
REMOTE_ARM_COMBO = frozenset({"rt", "start"})
REMOTE_ZERO_COMBO = frozenset({"rs"})
REMOTE_BUTTON_FIELDS = ("a", "b", "x", "y", "lb", "rb",
                        "lt", "rt", "ls", "rs", "back", "start")
REMOTE_COMBO_ROUTES = (
    (REMOTE_ARM_COMBO, "arm"),
    (REMOTE_ZERO_COMBO, "cmd_zero"),
)


def remote_button_routes(prev_down, cur_down):
    """Return board actions for newly-completed button combos.

    A combo fires when ALL its buttons are down now but were NOT all down in
    the previous state — order-independent (R2-then-Start == Start-then-R2),
    no repeat while held, no fire on release. Re-completing after a partial
    release fires again (a genuine new edge; the state machine rejects
    invalid transitions with a warning)."""
    routes = []
    for combo, route in REMOTE_COMBO_ROUTES:
        if combo <= cur_down and not combo <= prev_down:
            routes.append(route)
    return routes


KEY_AXIS_MAP = {
    "w": ("vx", 1), "s": ("vx", -1),
    "a": ("vy", 1), "d": ("vy", -1),
    "q": ("vyaw", 1), "e": ("vyaw", -1),
}

CMD_AXES = ("vx", "vy", "vyaw")


def ramp_toward(cmd, target, cmd_max, dt,
                accel=CMD_RAMP_ACCEL, decel=CMD_RAMP_DECEL):
    """Ramp `cmd` toward an explicit target dict (remote sticks): accelerate
    away from the current magnitude, decelerate toward smaller/zero targets."""
    new = dict(cmd)
    for i, axis in enumerate(CMD_AXES):
        t = max(-cmd_max[i], min(cmd_max[i], target.get(axis, 0.0)))
        shrinking = (t == 0.0
                    or (new[axis] * t >= 0.0 and abs(t) < abs(new[axis])))
        rate = decel if shrinking else accel
        delta = t - new[axis]
        step = max(-rate * dt, min(rate * dt, delta))
        new[axis] = new[axis] + step
    return new


def remote_stick_to_cmd(lx, ly, rx, cmd_max,
                        deadzone=REMOTE_STICK_DEADZONE):
    """Booster remote (RemoteControllerState) stick mapping, vendor-aligned
    (booster_deploy JoystickConfig: left stick = vx/vy, right stick = vyaw,
    threshold 0.1). Definition: ly front=-1, lx left=-1, rx left=-1.
    Push-stick-right -> strafe right (ROS vy<0); push-right-stick-right ->
    turn right (vyaw<0) — sign constants are field-tunable."""
    def dz(v):
        v = float(v)
        return 0.0 if abs(v) < deadzone else v

    def clamp(v, m):
        return max(-m, min(m, v))

    return {
        "vx": clamp(-dz(ly) * cmd_max[0], cmd_max[0]),
        "vy": clamp(REMOTE_VY_SIGN * dz(lx) * cmd_max[1], cmd_max[1]),
        "vyaw": clamp(REMOTE_VYAW_SIGN * dz(rx) * cmd_max[2], cmd_max[2]),
    }


def ramp_command(cmd, held_keys, cmd_max, dt,
                 accel=CMD_RAMP_ACCEL, decel=CMD_RAMP_DECEL):
    """Walk-style teleop dynamics: each axis ramps toward the direction of the
    currently held keys at `accel`, and back to zero at `decel` when released.
    Releasing everything brings the robot to a standstill (policy keeps
    balancing in place with zero commands)."""
    drive = {axis: 0.0 for axis in CMD_AXES}
    for key in held_keys:
        axis, sign = KEY_AXIS_MAP.get(key, (None, 0))
        if axis is not None:
            drive[axis] += sign
    target = {}
    for i, axis in enumerate(CMD_AXES):
        target[axis] = max(-cmd_max[i], min(cmd_max[i], drive[axis] * cmd_max[i]))
    return ramp_toward(cmd, target, cmd_max, dt, accel=accel, decel=decel)


class PolicyEngine:
    """Builds the observation, runs inference, maps actions to K1 joint targets."""

    def __init__(self, cfg, backend):
        self.cfg = cfg
        self.backend = backend
        self.prev_actions = np.zeros(cfg.policy_joint_count, dtype=np.float32)
        self.prev_obs = None
        if cfg.history_type == "prev_actions":
            self.action_history = [np.zeros(cfg.policy_joint_count, dtype=np.float32)
                                   for _ in range(cfg.history_len)]
        elif cfg.history_type == "prev_obs":
            self.obs_history = []

    def build_obs(self, q_k1, dq_k1, imu_rpy, imu_gyro, cmd):
        parts = []
        cfg = self.cfg
        idx = cfg.policy_joint_to_k1_index
        for block in cfg.obs_blocks:
            t, scale = block["type"], block["scale"]
            if t == "joint_pos_rel":
                vals = np.array([q_k1[i] for i in idx], dtype=np.float32)
                defaults = np.array([cfg.default_joint_pos[i] for i in idx], dtype=np.float32)
                parts.append((vals - defaults) * scale)
            elif t == "joint_vel":
                parts.append(np.array([dq_k1[i] for i in idx], dtype=np.float32) * scale)
            elif t == "imu_gravity":
                parts.append(_projected_gravity(imu_rpy[0], imu_rpy[1]) * scale)
            elif t == "imu_rpy":
                parts.append(np.array(imu_rpy, dtype=np.float32) * scale)
            elif t == "imu_gyro":
                parts.append(np.array(imu_gyro, dtype=np.float32) * scale)
            elif t == "commands":
                cmd_vec = np.array([cmd.get(k, 0.0) for k in CMD_NAMES], dtype=np.float32)
                parts.append(np.clip(cmd_vec, [-m for m in cfg.cmd_max], cfg.cmd_max) * scale)
            elif t == "prev_actions":
                parts.append(self.prev_actions * scale)
        obs = np.concatenate(parts).astype(np.float32)

        if cfg.history_type == "prev_actions":
            hist = np.concatenate(self.action_history).astype(np.float32)
            obs = np.concatenate([obs, hist])
        elif cfg.history_type == "prev_obs":
            for old in self.obs_history:
                obs = np.concatenate([obs, old])
        return obs

    def step(self, obs):
        cfg = self.cfg
        if cfg.history_type == "prev_obs":
            self.obs_history.append(obs)
            self.obs_history = self.obs_history[-cfg.history_len:]
        action = self.backend.infer(obs)
        action = np.clip(action, -cfg.action_clip_rad, cfg.action_clip_rad)
        self.prev_actions = action.copy()
        if cfg.history_type == "prev_actions":
            self.action_history.pop(0)
            self.action_history.append(action.copy())
        return action

    def joint_targets(self, action):
        """Map policy actions to full 22-joint q targets (clamped to joint_limits).

        Blend-in lerping from the hold pose happens in the node, which owns the
        hold pose snapshot from when PLAY started.
        """
        cfg = self.cfg
        q = list(cfg.default_joint_pos)
        for slot, k1_idx in enumerate(cfg.policy_joint_to_k1_index):
            raw = cfg.default_joint_pos[k1_idx] + cfg.action_scale[k1_idx] * action[slot]
            q[k1_idx] = raw
        for i in range(len(q)):
            q[i] = min(max(q[i], cfg.joint_limits_min[i]), cfg.joint_limits_max[i])
        return q


def build_low_cmd_payload(cfg, q_targets, kp, kd, tau_ff, weight=1.0):
    """Assemble the LowCmd content as plain data (message wrapping lives in the node).

    Returns (cmd_type, per-motor rows) where each row is (mode, q, dq, tau, kp, kd, weight).
    """
    rows = []
    for i in range(len(q_targets)):
        rows.append((0, float(q_targets[i]), 0.0, float(tau_ff[i]),
                     float(kp[i]), float(kd[i]), float(weight)))
    return 0, rows

"""Policy package config: schema, validation, and constants for the K1 motion board.

A policy package is a directory under policies/ containing policy.json plus the
checkpoint file it references. Values follow the vendor K1 references from
booster_deploy robots/k1.py (see policies/_template/policy.json).
"""
import json
import os

K1_JOINT_COUNT = 22
K1_JOINT_NAMES = [
    "head_yaw", "head_pitch",
    "left_shoulder_pitch", "left_shoulder_roll", "left_elbow_pitch", "left_elbow_yaw",
    "right_shoulder_pitch", "right_shoulder_roll", "right_elbow_pitch", "right_elbow_yaw",
    "left_hip_pitch", "left_hip_roll", "left_hip_yaw", "left_knee_pitch",
    "left_ankle_pitch", "left_ankle_roll",
    "right_hip_pitch", "right_hip_roll", "right_hip_yaw", "right_knee_pitch",
    "right_ankle_pitch", "right_ankle_roll",
]

OBS_BLOCK_TYPES = (
    "joint_pos_rel", "joint_vel", "imu_gravity", "imu_rpy", "imu_gyro",
    "commands", "prev_actions",
)
HISTORY_TYPES = ("none", "prev_actions", "prev_obs")

CMD_NAMES = ("vx", "vy", "vyaw")


class ConfigError(ValueError):
    pass


def _require(cond, msg):
    if not cond:
        raise ConfigError(msg)


def _vec(value, length, name):
    _require(isinstance(value, list) and len(value) == length,
             f"{name}: expected list of {length} numbers, got {value!r}")
    for x in value:
        _require(isinstance(x, (int, float)) and not isinstance(x, bool),
                 f"{name}: non-numeric entry {x!r}")
    return [float(x) for x in value]


class PolicyConfig:
    def __init__(self, raw, package_dir):
        self.raw = raw
        self.package_dir = package_dir
        self.name = raw["name"]
        self.rate_hz = float(raw["rate_hz"])
        _require(4.0 <= self.rate_hz <= 200.0, f"{self.name}: rate_hz out of sane range")

        self.policy_file = raw["policy_file"]
        _require(os.path.isfile(os.path.join(package_dir, self.policy_file)),
                 f"{self.name}: policy_file '{self.policy_file}' not found in package")

        self.policy_joint_to_k1_index = list(raw["policy_joint_to_k1_index"])
        _require(all(isinstance(i, int) and 0 <= i < K1_JOINT_COUNT
                     for i in self.policy_joint_to_k1_index),
                 f"{self.name}: policy_joint_to_k1_index entries must be ints in [0,21]")
        _require(len(set(self.policy_joint_to_k1_index)) == len(self.policy_joint_to_k1_index),
                 f"{self.name}: duplicate entries in policy_joint_to_k1_index")
        self.policy_joint_count = len(self.policy_joint_to_k1_index)

        self.default_joint_pos = _vec(raw["default_joint_pos"], K1_JOINT_COUNT, "default_joint_pos")

        hold = raw["hold_joints"]
        self.hold_kp = float(hold["kp"])
        self.hold_kd = float(hold["kd"])

        act = raw["action"]
        self.action_scale = self._parse_action_scale(act["scale"])
        self.action_clip_rad = float(act["clip_rad"])
        self.action_blend_in_s = float(act["blend_in_s"])
        _require(self.action_blend_in_s >= 0.0, "action.blend_in_s must be >= 0")
        self.action_tau_ff = _vec(act["tau_ff"], K1_JOINT_COUNT, "action.tau_ff")
        self.action_kp = _vec(act["kp"], K1_JOINT_COUNT, "action.kp")
        self.action_kd = _vec(act["kd"], K1_JOINT_COUNT, "action.kd")

        obs = raw["obs"]
        self.obs_blocks = []
        for block in obs["blocks"]:
            _require(block["type"] in OBS_BLOCK_TYPES,
                     f"obs block type '{block.get('type')}' not in {OBS_BLOCK_TYPES}")
            self.obs_blocks.append({"type": block["type"], "scale": float(block.get("scale", 1.0))})
        self.history_type = obs.get("history_type", "none")
        self.history_len = int(obs.get("history_len", 0))
        _require(self.history_type in HISTORY_TYPES, f"obs.history_type must be one of {HISTORY_TYPES}")
        _require(self.history_len >= 0, "obs.history_len must be >= 0")
        if self.history_type == "prev_actions":
            _require(self.history_len <= 10, "obs history_len > 10 is probably a config error")

        cmd = raw["commands"]
        self.cmd_max = [float(cmd["vx_max"]), float(cmd["vy_max"]), float(cmd["vyaw_max"])]
        self.cmd_step = float(cmd["step"])

        lim = raw["joint_limits_rad"]
        self.joint_limits_min = _vec(lim["min"], K1_JOINT_COUNT, "joint_limits_rad.min")
        self.joint_limits_max = _vec(lim["max"], K1_JOINT_COUNT, "joint_limits_rad.max")
        for i in range(K1_JOINT_COUNT):
            _require(self.joint_limits_min[i] < self.joint_limits_max[i],
                     f"joint_limits_rad: min[{i}] >= max[{i}]")

        prep = raw["prepare_state"]
        self.prepare_joint_pos = _vec(prep["joint_pos"], K1_JOINT_COUNT, "prepare_state.joint_pos")
        self.prepare_kp = _vec(prep["kp"], K1_JOINT_COUNT, "prepare_state.kp")
        self.prepare_kd = _vec(prep["kd"], K1_JOINT_COUNT, "prepare_state.kd")
        self.prepare_interpolation_s = float(prep["interpolation_s"])

        saf = raw["safety"]
        self.temp_warn_c = float(saf["temp_warn_c"])
        self.temp_stop_c = float(saf["temp_stop_c"])
        _require(self.temp_warn_c < self.temp_stop_c, "safety: temp_warn_c must be < temp_stop_c")
        self.low_state_timeout_s = float(saf["low_state_timeout_s"])
        self.upright_roll_max_rad = float(saf["upright_roll_max_rad"])
        self.upright_pitch_max_rad = float(saf["upright_pitch_max_rad"])

        self.obs_dim = self._compute_obs_dim()

    def _parse_action_scale(self, value):
        """Scalar broadcasts to all joints; a list must carry all 22 per-joint
        scales (K1 order). Per-joint scales are the mjlab default (env.yaml
        actions.joint_pos.scale, e.g. knee 0.35, hip_yaw 0.12, ankle 0.19)."""
        if isinstance(value, bool):
            raise ConfigError("action.scale: boolean is not a scale")
        if isinstance(value, (int, float)):
            return [float(value)] * K1_JOINT_COUNT
        if isinstance(value, list) and len(value) == K1_JOINT_COUNT:
            return _vec(value, K1_JOINT_COUNT, "action.scale")
        raise ConfigError("action.scale: expected a scalar or a list of "
                          f"{K1_JOINT_COUNT} per-joint scales")

    def _compute_obs_dim(self):
        dim = 0
        for block in self.obs_blocks:
            t = block["type"]
            if t in ("joint_pos_rel", "joint_vel", "prev_actions"):
                dim += self.policy_joint_count
            elif t in ("imu_gravity", "imu_rpy", "imu_gyro", "commands"):
                dim += 3
        if self.history_type == "prev_obs":
            dim *= 1 + self.history_len
        elif self.history_type == "prev_actions":
            dim += self.policy_joint_count * self.history_len
        return dim

    def hold_indices(self):
        return sorted(set(range(K1_JOINT_COUNT)) - set(self.policy_joint_to_k1_index))

    def package_path(self, *parts):
        return os.path.join(self.package_dir, *parts)


def load_policy_config(package_dir):
    cfg_path = os.path.join(package_dir, "policy.json")
    _require(os.path.isfile(cfg_path), f"no policy.json in {package_dir}")
    with open(cfg_path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    return PolicyConfig(raw, package_dir)


def discover_policies(policies_root):
    packages = {}
    if not os.path.isdir(policies_root):
        return packages
    for entry in sorted(os.listdir(policies_root)):
        pkg_dir = os.path.join(policies_root, entry)
        if entry.startswith("_") or not os.path.isdir(pkg_dir):
            continue
        if os.path.isfile(os.path.join(pkg_dir, "policy.json")):
            packages[entry] = pkg_dir
    return packages

import json
import os

import numpy as np
import pytest

from backend.policy_config import PolicyConfig
from backend.policy_engine import (PolicyEngine, _projected_gravity,
                                   build_low_cmd_payload, ramp_command,
                                   ramp_toward, remote_stick_to_cmd,
                                   remote_button_routes, KEY_AXIS_MAP,
                                   REMOTE_RAMP_ACCEL, REMOTE_RAMP_DECEL)

TEMPLATE_DIR = os.path.normpath(os.path.join(
    os.path.dirname(__file__), "..", "policies", "_template"))


def _cfg(mutate=None):
    with open(os.path.join(TEMPLATE_DIR, "policy.json"), "r", encoding="utf-8") as f:
        raw = json.load(f)
    if mutate:
        mutate(raw)
    return PolicyConfig(raw, TEMPLATE_DIR)


class FakeBackend:
    def __init__(self, action):
        self.action = np.array(action, dtype=np.float32)
        self.calls = 0

    def infer(self, obs):
        self.calls += 1
        self.last_obs = obs
        return self.action


def _sim_q(cfg, value=0.1):
    return [value if i in cfg.policy_joint_to_k1_index else cfg.default_joint_pos[i]
            for i in range(22)]


def test_projected_gravity_upright_is_down():
    g = _projected_gravity(0.0, 0.0)
    assert g[2] == pytest.approx(1.0)
    assert g[0] == pytest.approx(0.0)


def test_projected_gravity_pitch():
    g = _projected_gravity(0.0, -1.434)
    assert g[0] == pytest.approx(0.9908, abs=1e-2)
    assert g[2] == pytest.approx(0.135, abs=1e-2)


def test_obs_dimensions_match_config():
    cfg = _cfg()
    eng = PolicyEngine(cfg, FakeBackend(np.zeros(12)))
    obs = eng.build_obs(_sim_q(cfg), [0.0] * 22, [0.0, 0.0, 0.0], [0.0] * 3,
                        {"vx": 0.0, "vy": 0.0, "vyaw": 0.0})
    assert obs.shape == (cfg.obs_dim,)
    assert obs.dtype == np.float32


def test_joint_pos_rel_block_is_offset_from_default():
    cfg = _cfg()
    eng = PolicyEngine(cfg, FakeBackend(np.zeros(12)))
    obs = eng.build_obs(_sim_q(cfg, value=0.0), [0.0] * 22, [0.0, 0.0, 0.0], [0.0] * 3,
                        {"vx": 0.0, "vy": 0.0, "vyaw": 0.0})
    assert np.all(obs[:12] == 0.0)
    obs2 = eng.build_obs(_sim_q(cfg, value=0.1), [0.0] * 22, [0.0, 0.0, 0.0], [0.0] * 3,
                         {"vx": 0.0, "vy": 0.0, "vyaw": 0.0})
    assert np.all(obs2[:12] == pytest.approx(0.1))


def test_commands_block_clamped():
    cfg = _cfg()
    eng = PolicyEngine(cfg, FakeBackend(np.zeros(12)))
    obs = eng.build_obs(_sim_q(cfg), [0.0] * 22, [0.0, 0.0, 0.0], [0.0] * 3,
                        {"vx": 99.0, "vy": 0.0, "vyaw": -99.0})
    cmd_block = obs[-3:]
    assert cmd_block[0] == pytest.approx(cfg.cmd_max[0])
    assert cmd_block[2] == pytest.approx(-cfg.cmd_max[2])


def test_prev_actions_history_rotates():
    def mutate(raw):
        raw["obs"]["history_type"] = "prev_actions"
        raw["obs"]["history_len"] = 2
    cfg = _cfg(mutate)
    eng = PolicyEngine(cfg, FakeBackend(np.full(12, 0.25)))
    q = _sim_q(cfg)

    def build():
        return eng.build_obs(q, [0.0] * 22, [0.0, 0.0, 0.0], [0.0] * 3,
                             {"vx": 0, "vy": 0, "vyaw": 0})

    obs1 = build()
    assert obs1[-24:-12] == pytest.approx(0.0)
    assert obs1[-12:] == pytest.approx(0.0)

    eng.step(obs1)
    obs2 = build()
    assert obs2[-24:-12] == pytest.approx(0.0)
    assert obs2[-12:] == pytest.approx(0.25)

    eng.step(obs2)
    obs3 = build()
    assert obs3[-24:-12] == pytest.approx(0.25)
    assert obs3[-12:] == pytest.approx(0.25)


def test_per_joint_action_scale_applies_by_k1_index():
    def mutate(raw):
        raw["action"]["scale"] = [1.0] * 22
        raw["action"]["scale"][13] = 0.35
        raw["action"]["scale"][19] = 0.12
        raw["action"]["scale"][3] = 0.25
        raw["policy_joint_to_k1_index"] = [13, 19, 3]
    cfg = _cfg(mutate)
    eng = PolicyEngine(cfg, FakeBackend(np.zeros(3)))
    q = eng.joint_targets(np.array([1.0, 2.0, 4.0]))
    assert q[13] == pytest.approx(0.35)
    assert q[19] == pytest.approx(0.24)
    assert q[3] == pytest.approx(-1.3 + 1.0)
    assert q[0] == 0.0


def test_scalar_action_scale_still_broadcasts():
    def mutate(raw):
        raw["action"]["scale"] = 0.5
    cfg = _cfg(mutate)
    assert cfg.action_scale == [0.5] * 22


def test_bad_action_scale_rejected():
    def mutate(raw):
        raw["action"]["scale"] = [0.5, 0.5]
    with pytest.raises(Exception, match="action.scale"):
        _cfg(mutate)


def test_action_clip():
    cfg = _cfg()
    eng = PolicyEngine(cfg, FakeBackend(np.full(12, 10.0)))
    action = eng.step(np.zeros(cfg.obs_dim, dtype=np.float32))
    assert np.all(action <= cfg.action_clip_rad)


def test_joint_targets_map_and_clamp():
    cfg = _cfg()

    def set_tight_limits(raw):
        raw["joint_limits_rad"]["min"] = [-0.05] * 22
        raw["joint_limits_rad"]["max"] = [0.05] * 22
    cfg = _cfg(set_tight_limits)
    eng = PolicyEngine(cfg, FakeBackend(np.zeros(12)))
    q = eng.joint_targets(np.full(12, 10.0))
    assert len(q) == 22
    assert all(cfg.joint_limits_min[i] - 1e-6 <= v <= cfg.joint_limits_max[i] + 1e-6
               for i, v in enumerate(q))
    for slot, idx in enumerate(cfg.policy_joint_to_k1_index):
        expected = cfg.default_joint_pos[idx] + cfg.action_scale[idx] * 10.0
        expected = min(max(expected, cfg.joint_limits_min[idx]), cfg.joint_limits_max[idx])
        assert q[idx] == pytest.approx(expected)


def test_joint_targets_hold_default_for_non_policy_joints():
    cfg = _cfg()
    eng = PolicyEngine(cfg, FakeBackend(np.zeros(12)))
    q = eng.joint_targets(np.full(12, 1.0))
    for i in range(10):
        assert q[i] == cfg.default_joint_pos[i]


def test_build_low_cmd_payload_rows():
    cfg = _cfg()
    q = [0.1] * 22
    cmd_type, rows = build_low_cmd_payload(cfg, q, [10.0] * 22, [1.0] * 22, [0.0] * 22)
    assert cmd_type == 0
    assert len(rows) == 22
    mode, qq, dq, tau, kp, kd, weight = rows[14]
    assert (mode, qq, dq, tau, kp, kd, weight) == (0, 0.1, 0.0, 0.0, 10.0, 1.0, 1.0)


def test_ramp_command_hold_accelerates_and_release_stops():
    cmd_max = [1.0, 0.75, 1.0]
    dt = 0.02
    cmd = {"vx": 0.0, "vy": 0.0, "vyaw": 0.0}
    for _ in range(100):
        cmd = ramp_command(cmd, {"w"}, cmd_max, dt)
    assert cmd["vx"] == pytest.approx(cmd_max[0])
    assert cmd["vy"] == pytest.approx(0.0, abs=1e-6)
    for _ in range(100):
        cmd = ramp_command(cmd, set(), cmd_max, dt)
    assert cmd["vx"] == pytest.approx(0.0, abs=1e-6)


def test_ramp_command_decay_faster_than_accel():
    cmd_max = [1.0, 0.75, 1.0]
    dt = 0.02
    cmd = {"vx": 1.0, "vy": 0.0, "vyaw": 0.0}
    steps_to_zero = 0
    while cmd["vx"] > 0.0 and steps_to_zero < 500:
        cmd = ramp_command(cmd, set(), cmd_max, dt)
        steps_to_zero += 1
    assert steps_to_zero * dt <= 0.6


def test_ramp_command_opposite_keys_cancel():
    cmd_max = [1.0, 0.75, 1.0]
    cmd = {"vx": 0.0, "vy": 0.0, "vyaw": 0.0}
    for _ in range(50):
        cmd = ramp_command(cmd, {"w", "s"}, cmd_max, 0.02)
    assert cmd["vx"] == pytest.approx(0.0, abs=1e-6)


def test_ramp_command_clamps_at_max():
    cmd_max = [1.0, 0.75, 1.0]
    cmd = {"vx": 0.0, "vy": 0.0, "vyaw": 0.0}
    for _ in range(200):
        cmd = ramp_command(cmd, {"q"}, cmd_max, 0.02)
    assert cmd["vyaw"] == pytest.approx(cmd_max[2])
    assert cmd["vyaw"] >= -cmd_max[2]


def test_key_axis_map_covers_all_teleop_keys():
    assert set(KEY_AXIS_MAP.keys()) == {"w", "a", "s", "d", "q", "e"}


def test_remote_stick_forward_maps_to_positive_vx():
    cmd_max = [1.0, 0.75, 1.0]
    c = remote_stick_to_cmd(0.0, -0.8, 0.0, cmd_max)
    assert c["vx"] == pytest.approx(0.8)
    assert c["vy"] == pytest.approx(0.0)
    assert c["vyaw"] == pytest.approx(0.0)


def test_remote_stick_strafe_and_turn_signs():
    cmd_max = [1.0, 0.75, 1.0]
    right = remote_stick_to_cmd(1.0, 0.0, 0.0, cmd_max)
    assert right["vy"] == pytest.approx(-cmd_max[1])
    turn = remote_stick_to_cmd(0.0, 0.0, 1.0, cmd_max)
    assert turn["vyaw"] == pytest.approx(-cmd_max[2])


def test_remote_stick_deadzone():
    cmd_max = [1.0, 0.75, 1.0]
    idle = remote_stick_to_cmd(0.05, 0.09, -0.05, cmd_max)
    assert idle == {"vx": 0.0, "vy": 0.0, "vyaw": 0.0}


def test_remote_stick_clamps_at_max():
    cmd_max = [1.0, 0.75, 1.0]
    full = remote_stick_to_cmd(-1.0, -1.0, -1.0, cmd_max)
    assert full["vx"] == pytest.approx(cmd_max[0])
    assert full["vy"] == pytest.approx(cmd_max[1])
    assert full["vyaw"] == pytest.approx(cmd_max[2])


def test_ramp_toward_accelerates_then_decelerates():
    cmd_max = [1.0, 0.75, 1.0]
    cmd = {"vx": 0.0, "vy": 0.0, "vyaw": 0.0}
    target = {"vx": 0.5, "vy": 0.0, "vyaw": 0.0}
    for _ in range(100):
        cmd = ramp_toward(cmd, target, cmd_max, 0.02,
                          accel=REMOTE_RAMP_ACCEL, decel=REMOTE_RAMP_DECEL)
    assert cmd["vx"] == pytest.approx(0.5)
    for _ in range(100):
        cmd = ramp_toward(cmd, {"vx": 0.0, "vy": 0.0, "vyaw": 0.0}, cmd_max, 0.02,
                          accel=REMOTE_RAMP_ACCEL, decel=REMOTE_RAMP_DECEL)
    assert cmd["vx"] == pytest.approx(0.0, abs=1e-6)


def test_remote_combo_fires_once_when_completed():
    assert remote_button_routes(frozenset(), frozenset({"rt", "start"})) == ["arm"]


def test_remote_combo_order_independent():
    assert remote_button_routes(frozenset({"start"}), frozenset({"rt", "start"})) == ["arm"]
    assert remote_button_routes(frozenset({"rt"}), frozenset({"rt", "start"})) == ["arm"]


def test_remote_combo_no_repeat_while_held():
    assert remote_button_routes(frozenset({"rt", "start"}), frozenset({"rt", "start"})) == []


def test_remote_combo_no_fire_on_release():
    assert remote_button_routes(frozenset({"rt", "start"}), frozenset({"rt"})) == []
    assert remote_button_routes(frozenset({"rt", "start"}), frozenset()) == []


def test_remote_combo_refires_after_partial_release():
    assert remote_button_routes(frozenset({"rt"}), frozenset({"rt", "start"})) == ["arm"]


def test_remote_combo_bare_start_alone_does_not_arm():
    assert remote_button_routes(frozenset(), frozenset({"start"})) == []
    assert remote_button_routes(frozenset(), frozenset({"lt", "start"})) == []


def test_remote_rs_click_zero_cmd():
    assert remote_button_routes(frozenset(), frozenset({"rs"})) == ["cmd_zero"]


def test_remote_face_buttons_never_trigger_board():
    for combo in ({"a"}, {"b"}, {"x"}, {"y"}, {"a", "b"}, {"lb", "a"}):
        assert remote_button_routes(frozenset(), frozenset(combo)) == []

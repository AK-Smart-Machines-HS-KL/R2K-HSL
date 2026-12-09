import json
import os

import pytest

from backend.policy_config import (ConfigError, PolicyConfig, load_policy_config,
                                   discover_policies)

TEMPLATE_DIR = os.path.normpath(os.path.join(
    os.path.dirname(__file__), "..", "policies", "_template"))


def _template_raw():
    with open(os.path.join(TEMPLATE_DIR, "policy.json"), "r", encoding="utf-8") as f:
        return json.load(f)


def _write_pkg(tmp_path, raw):
    pkg = tmp_path / "mypolicy"
    pkg.mkdir()
    with open(pkg / "policy.json", "w", encoding="utf-8") as f:
        json.dump(raw, f)
    (pkg / "policy.pt").write_bytes(b"dummy")
    return str(pkg)


def test_template_loads():
    cfg = PolicyConfig(_template_raw(), TEMPLATE_DIR)
    assert cfg.policy_joint_count == 12
    assert cfg.policy_joint_to_k1_index == [10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21]
    assert cfg.obs_dim == 12 + 12 + 3 + 3 + 3


def test_hold_indices():
    cfg = PolicyConfig(_template_raw(), TEMPLATE_DIR)
    assert cfg.hold_indices() == list(range(10))


def test_discover_skips_template(tmp_path):
    root = tmp_path / "policies"
    root.mkdir()
    (root / "_template").mkdir()
    (root / "_template" / "policy.json").write_text("{}")
    (root / "good").mkdir()
    (root / "good" / "policy.json").write_text("{}")
    (root / "no_cfg").mkdir()
    assert list(discover_policies(str(root)).keys()) == ["good"]


def test_missing_policy_file_rejected(tmp_path):
    raw = _template_raw()
    raw["policy_file"] = "missing.onnx"
    with pytest.raises(ConfigError, match="not found"):
        PolicyConfig(raw, _write_pkg(tmp_path, raw))


def test_bad_joint_map_rejected(tmp_path):
    raw = _template_raw()
    raw["policy_joint_to_k1_index"] = [22]
    with pytest.raises(ConfigError, match="policy_joint_to_k1_index"):
        PolicyConfig(raw, _write_pkg(tmp_path, raw))


def test_duplicate_joint_map_rejected(tmp_path):
    raw = _template_raw()
    raw["policy_joint_to_k1_index"] = [10, 10]
    with pytest.raises(ConfigError, match="duplicate"):
        PolicyConfig(raw, _write_pkg(tmp_path, raw))


def test_bad_obs_block_rejected(tmp_path):
    raw = _template_raw()
    raw["obs"]["blocks"] = [{"type": "magic", "scale": 1.0}]
    with pytest.raises(ConfigError, match="obs block type"):
        PolicyConfig(raw, _write_pkg(tmp_path, raw))


def test_bad_temp_thresholds_rejected(tmp_path):
    raw = _template_raw()
    raw["safety"]["temp_warn_c"] = 80.0
    with pytest.raises(ConfigError, match="temp_warn"):
        PolicyConfig(raw, _write_pkg(tmp_path, raw))


def test_obs_dim_with_action_history(tmp_path):
    raw = _template_raw()
    raw["obs"]["history_type"] = "prev_actions"
    raw["obs"]["history_len"] = 4
    raw["policy_joint_to_k1_index"] = [10, 11, 12, 13]
    cfg = PolicyConfig(raw, _write_pkg(tmp_path, raw))
    base = 4 + 4 + 3 + 3 + 3
    assert cfg.obs_dim == base + 4 * 4


def test_load_policy_config_full(tmp_path):
    cfg = load_policy_config(_write_pkg(tmp_path, _template_raw()))
    assert cfg.name == "_template"
    assert cfg.prepare_interpolation_s == 1.0

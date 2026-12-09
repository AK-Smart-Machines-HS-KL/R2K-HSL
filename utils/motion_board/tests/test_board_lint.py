import json
import os
import re
import sys

BOARD_ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), ".."))
if BOARD_ROOT not in sys.path:
    sys.path.insert(0, BOARD_ROOT)

from backend.policy_config import PolicyConfig

TEMPLATE_DIR = os.path.join(BOARD_ROOT, "policies", "_template")
NODE_SRC = os.path.join(BOARD_ROOT, "backend", "board_node.py")


def _template_cfg():
    with open(os.path.join(TEMPLATE_DIR, "policy.json"), "r", encoding="utf-8") as f:
        raw = json.load(f)
    return PolicyConfig(raw, TEMPLATE_DIR)


def test_board_node_cfg_attributes_exist():
    """board_node.py is not unit-tested (needs rclpy) — this catches attribute
    drift between the node and the PolicyConfig schema before runtime.
    Born from the 2026-12-03 crash: cfg.prepare_state_joint_pos (wrong name,
    real attr: prepare_joint_pos) crashed ARM on the robot while the laptop
    smoke test never reached that line (stand-gate refusal)."""
    cfg = _template_cfg()
    with open(NODE_SRC, "r", encoding="utf-8") as f:
        src = f.read()
    used = set(re.findall(r"cfg\.(\w+)", src))
    assert used, "regex found nothing — board_node.py layout changed?"
    missing = [a for a in sorted(used) if not hasattr(cfg, a)]
    assert not missing, f"board_node.py references missing PolicyConfig attrs: {missing}"


def test_walk_policy_config_instantiates():
    walk_dir = os.path.join(BOARD_ROOT, "policies", "Walk")
    if not os.path.isdir(walk_dir):
        import pytest
        pytest.skip("Walk package not present")
    with open(os.path.join(walk_dir, "policy.json"), "r", encoding="utf-8") as f:
        raw = json.load(f)
    cfg = PolicyConfig(raw, walk_dir)
    assert cfg.obs_dim == 75
    assert cfg.policy_joint_count == 22
    assert cfg.prepare_joint_pos == cfg.default_joint_pos

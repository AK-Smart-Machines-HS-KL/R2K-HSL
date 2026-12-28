#!/usr/bin/env python3
"""Tests for the situation-dependent choice of rules and samples in the
R2K evaluator (corner kick, throw-in and kickoff after a goal).

The fragments are written to a temporary directory, so the tests do not
depend on the content of the real sample files.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'ai_tactics'))

import r2k_evaluator as ev

MODE = "3vs3"


@pytest.fixture
def fragments(tmp_path, monkeypatch):
    """Write minimal fragments; each one contains a unique marker line."""
    files = {
        "header.txt": "HEADER {{EXPLAIN_INSTRUCTION}}",
        "rules_core.txt": "MARK_RULES_CORE",
        f"rules_{MODE}.txt": "MARK_RULES_MODE",
        f"samples_{MODE}.txt": "MARK_SAMPLES_MODE",
        "rules_corner_kick_in.txt": "MARK_RULES_CORNER",
        "rules_ball_out.txt": "MARK_RULES_THROW_IN",
        "rules_kickoff.txt": "MARK_RULES_KICKOFF",
        "samples_kickoff.txt": "MARK_SAMPLES_KICKOFF_GENERIC",
    }
    for status in ("corner_kick_in", "ball_out"):
        for team in ("blue", "red"):
            files[f"samples_{status}_{team}_{MODE}.txt"] = (
                f"MARK_SAMPLES_{status}_{team}"
            )
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    monkeypatch.setattr(ev, "FRAGMENTS_DIR", str(tmp_path))
    monkeypatch.setattr(ev, "TEXT_MODE", False)
    monkeypatch.setattr(ev, "_prompt_cache", {})
    monkeypatch.setattr(ev, "_active_mode", MODE)
    monkeypatch.setattr(ev, "_active_n_blue", 3)
    monkeypatch.delenv("R2K_EXPLAIN", raising=False)
    return tmp_path


@pytest.mark.parametrize("status", ["corner_kick_in", "ball_out"])
@pytest.mark.parametrize("team", ["blue", "red"])
def test_restart_team_samples_are_loaded(fragments, status, team):
    prompt = ev._assemble_prompt(status, MODE, 3, team)
    other = "red" if team == "blue" else "blue"
    assert f"MARK_SAMPLES_{status}_{team}" in prompt
    assert f"MARK_SAMPLES_{status}_{other}" not in prompt


def test_goal_loads_kickoff_rules_and_generic_samples(fragments):
    prompt = ev._assemble_prompt("goal", MODE, 3, "red")
    assert "MARK_RULES_KICKOFF" in prompt
    assert "MARK_SAMPLES_KICKOFF_GENERIC" in prompt


def test_goal_prefers_restart_team_kickoff_samples(fragments):
    (fragments / f"samples_kickoff_red_{MODE}.txt").write_text(
        "MARK_SAMPLES_KICKOFF_RED"
    )
    prompt = ev._assemble_prompt("goal", MODE, 3, "red")
    assert "MARK_SAMPLES_KICKOFF_RED" in prompt
    assert "MARK_SAMPLES_KICKOFF_GENERIC" not in prompt


def test_playing_loads_no_set_piece_fragments(fragments):
    prompt = ev._assemble_prompt("playing", MODE, 3, None)
    for marker in ("MARK_RULES_CORNER", "MARK_RULES_THROW_IN",
                   "MARK_RULES_KICKOFF", "MARK_SAMPLES_KICKOFF_GENERIC"):
        assert marker not in prompt


@pytest.mark.parametrize("status,team,phase_rules,phase_samples", [
    ("corner_kick_in", "blue", "MARK_RULES_CORNER", "MARK_SAMPLES_corner_kick_in_blue"),
    ("ball_out", "red", "MARK_RULES_THROW_IN", "MARK_SAMPLES_ball_out_red"),
    ("goal", "blue", "MARK_RULES_KICKOFF", "MARK_SAMPLES_KICKOFF_GENERIC"),
])
def test_fragment_order_is_unchanged(fragments, status, team, phase_rules, phase_samples):
    prompt = ev._assemble_prompt(status, MODE, 3, team)
    order = ["HEADER", "MARK_RULES_CORE", phase_rules, "MARK_RULES_MODE",
             phase_samples, "MARK_SAMPLES_MODE"]
    positions = [prompt.index(marker) for marker in order]
    assert positions == sorted(positions)


def test_prompt_cache_separates_restart_teams_after_goal(fragments):
    (fragments / f"samples_kickoff_blue_{MODE}.txt").write_text(
        "MARK_SAMPLES_KICKOFF_BLUE"
    )
    blue = ev._get_sys_prompt("goal", "blue")
    red = ev._get_sys_prompt("goal", "red")
    assert "MARK_SAMPLES_KICKOFF_BLUE" in blue
    assert "MARK_SAMPLES_KICKOFF_BLUE" not in red


def test_match_context_size_fits_set_piece_prompts():
    # Measured 2026-12-19: corner kick blue with --explain needs 5009 tokens.
    if "R2K_NUM_CTX" in os.environ:
        pytest.skip("context size set explicitly via R2K_NUM_CTX")
    assert ev.OLLAMA_NUM_CTX >= 8192

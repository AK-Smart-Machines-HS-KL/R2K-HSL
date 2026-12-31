#!/usr/bin/env python3
"""Tests for the rule-based end of corner kicks and kick-ins (restart_rules.py).

The referee tests at the end run RefereeNode with small ROS stand-ins, so they
need no ROS installation.

Author: Donald Richter Donchi (project B2, R-ZWEI KICKERS)
Version 1.0, 2026-12-29
Version 1.1, 2026-12-29: corner kick only, 30 s; throw-in keeps team behaviour
Version 1.2, 2026-12-31: the kick-in ends by the rules as well
"""

import json
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from restart_rules import (BALL_IN_PLAY_DISTANCE_M, RESTART_TIME_LIMIT_S,  # noqa: E402
                           rule_based_restart_step)

FLAG = {"x": 4.3, "y": 2.8}


def test_ball_not_yet_placed_does_not_end_the_restart():
    # The ball is still at its out position (0.3 m from the flag) right after the whistle.
    placed, reason = rule_based_restart_step({"x": 4.6, "y": 2.75}, FLAG, False, 0.1)
    assert (placed, reason) == (False, None)


def test_placed_ball_with_bot_close_does_not_end_the_restart():
    # A bot standing next to the ball is no longer a reason to end the corner.
    placed, reason = rule_based_restart_step({"x": 4.32, "y": 2.79}, FLAG, False, 3.0)
    assert (placed, reason) == (True, None)


def test_restart_goes_on_after_five_seconds():
    placed, reason = rule_based_restart_step(FLAG, FLAG, True, 6.0)
    assert reason is None


def test_ball_played_ends_the_restart():
    moved = {"x": FLAG["x"] - BALL_IN_PLAY_DISTANCE_M - 0.01, "y": FLAG["y"]}
    assert rule_based_restart_step(moved, FLAG, True, 4.0) == (True, "ball_played")


def test_time_limit_ends_the_restart():
    assert rule_based_restart_step(FLAG, FLAG, True, RESTART_TIME_LIMIT_S + 0.1) == (True, "time_limit")


def test_time_limit_follows_the_rules():
    assert RESTART_TIME_LIMIT_S == 30.0  # Laws of the Game 2025, Law 13


# --- RefereeNode with ROS stand-ins -------------------------------------------

def _install_ros_stand_ins():
    class _Logger:
        def info(self, *_):
            pass

        def error(self, msg):
            raise AssertionError(msg)

    class _Client:
        def service_is_ready(self):
            return False

    class _Publisher:
        def __init__(self):
            self.messages = []

        def publish(self, msg):
            self.messages.append(msg)

    class _Node:
        def __init__(self, *_):
            pass

        def create_subscription(self, *_):
            return None

        def create_publisher(self, *_):
            return _Publisher()

        def create_client(self, *_):
            return _Client()

        def get_logger(self):
            return _Logger()

    class _Message:
        def __init__(self):
            self.data = ""

    modules = {
        "rclpy": types.ModuleType("rclpy"),
        "rclpy.node": types.ModuleType("rclpy.node"),
        "std_msgs": types.ModuleType("std_msgs"),
        "std_msgs.msg": types.ModuleType("std_msgs.msg"),
        "geometry_msgs": types.ModuleType("geometry_msgs"),
        "geometry_msgs.msg": types.ModuleType("geometry_msgs.msg"),
        "gazebo_msgs": types.ModuleType("gazebo_msgs"),
        "gazebo_msgs.srv": types.ModuleType("gazebo_msgs.srv"),
    }
    modules["rclpy.node"].Node = _Node
    modules["std_msgs.msg"].String = _Message
    modules["geometry_msgs.msg"].Twist = _Message
    modules["gazebo_msgs.srv"].SetEntityState = object
    for name, module in modules.items():
        sys.modules.setdefault(name, module)


@pytest.fixture
def referee(monkeypatch):
    _install_ros_stand_ins()
    import referee_node
    clock = {"now": 1000.0}
    monkeypatch.setattr(referee_node.time, "time", lambda: clock["now"])
    node = referee_node.RefereeNode()
    return node, clock


def _frame(node, ball, bots):
    entities = {"soccer_ball": ball, **bots}
    msg = types.SimpleNamespace(data=json.dumps({"entities": entities}))
    node.pos_callback(msg)


BOTS = {"blue_1": {"x": -4.0, "y": 0.0}, "blue_2": {"x": 4.1, "y": 2.85},
        "red_1": {"x": 4.3, "y": -0.6}, "red_2": {"x": 4.0, "y": 0.8}}


def _start_corner(node):
    node._start_set_piece("corner_kick_in", (FLAG["x"], FLAG["y"]), "blue", "red", BOTS)


def test_referee_keeps_corner_with_taker_at_the_ball(referee):
    node, clock = referee
    _start_corner(node)
    for step in range(80):  # 8 s, blue_2 stands 0.2 m from the ball
        clock["now"] += 0.1
        _frame(node, FLAG, BOTS)
    assert node.status == "corner_kick_in"
    assert all(node.frozen_bots[b] > clock["now"] for b in ("red_1", "red_2"))


def test_referee_ends_corner_when_ball_is_played(referee):
    node, clock = referee
    _start_corner(node)
    clock["now"] += 0.1
    _frame(node, FLAG, BOTS)
    clock["now"] += 0.1
    _frame(node, {"x": 4.0, "y": 2.5}, BOTS)  # kicked: 0.42 m from the flag
    assert node.status == "playing"
    assert node.frozen_bots == {}


def test_referee_ends_corner_after_time_limit(referee):
    node, clock = referee
    _start_corner(node)
    clock["now"] += RESTART_TIME_LIMIT_S + 0.5
    _frame(node, FLAG, BOTS)
    assert node.status == "playing"


def test_goal_kick_keeps_team_behaviour(referee):
    node, clock = referee
    node._start_set_piece("goal_kick", (3.5, 1.0), "red", "blue", BOTS)
    clock["now"] += 0.1
    _frame(node, {"x": 3.5, "y": 1.0}, {**BOTS, "red_1": {"x": 3.6, "y": 1.0}})
    assert node.status == "playing"  # restart team within 0.3 m ends it, as before


KICK_IN_BALL = {"x": 2.0, "y": 3.0}
KICK_IN_BOTS = {"blue_1": {"x": -4.0, "y": 0.0}, "blue_2": {"x": 2.1, "y": 3.0},
                "red_1": {"x": 4.2, "y": 0.0}, "red_2": {"x": 1.7, "y": 0.9}}


def _start_kick_in(node):
    # Red pushed the ball over the upper sideline: blue kicks it in.
    node.position_history = [(0.0, KICK_IN_BOTS)]
    node.last_toucher = "red_2"
    node._apply_ball_out_penalty({"x": 2.0, "y": 3.1}, "sideline")


def test_referee_keeps_kick_in_with_taker_at_the_ball(referee):
    node, clock = referee
    _start_kick_in(node)
    for step in range(80):  # 8 s, blue_2 stands 0.1 m from the ball
        clock["now"] += 0.1
        _frame(node, KICK_IN_BALL, KICK_IN_BOTS)
    assert node.status == "ball_out"
    assert node.frozen_bots["red_2"] > clock["now"]


def test_referee_ends_kick_in_when_ball_is_played(referee):
    node, clock = referee
    _start_kick_in(node)
    clock["now"] += 0.1
    _frame(node, KICK_IN_BALL, KICK_IN_BOTS)
    clock["now"] += 0.1
    _frame(node, {"x": 2.2, "y": 2.6}, KICK_IN_BOTS)  # kicked: 0.45 m from the restart spot
    assert node.status == "playing"
    assert node.frozen_bots == {}


def test_referee_ends_kick_in_after_time_limit(referee):
    node, clock = referee
    _start_kick_in(node)
    clock["now"] += RESTART_TIME_LIMIT_S + 0.5
    _frame(node, KICK_IN_BALL, KICK_IN_BOTS)
    assert node.status == "playing"


def test_rule_based_restarts_are_corner_and_kick_in():
    from restart_rules import RULE_BASED_RESTARTS
    assert RULE_BASED_RESTARTS == ("corner_kick_in", "ball_out")

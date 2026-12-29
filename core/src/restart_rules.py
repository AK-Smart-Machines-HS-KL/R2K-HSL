"""Rule-based end of a corner kick and a throw-in for the R2K referee.

The HSL rules say that a corner kick and a throw-in are in play when the ball
is kicked and clearly moves, and that the kicking team has a time limit to take
it. This module holds that decision without ROS, so it can be unit-tested.

Author: Donald Richter Donchi (project B2, R-ZWEI KICKERS)
Version 1.0, 2026-12-29: first version (corner_kick_in, ball_out)
Version 1.1, 2026-12-29: time limit 45 s as in the current HSL rules (was 30 s)
"""

import math

# Restarts that end by the rules: the ball is played, or the time limit runs out.
RULE_BASED_RESTARTS = ("corner_kick_in", "ball_out")

# The ball is in play when it is kicked and clearly moves, or 45 s after the
# signal (HSL rules, Law 13 Free Kicks, FreeKickTime = 45 in common/variables.tex,
# github.com/RoboCup-HumanoidSoccerLeague/HSL-Rules; corner kick: Law 17,
# kick-in: Law 15).
RESTART_TIME_LIMIT_S = 45.0

# The referee places the ball with an async Gazebo call. The ball counts as
# placed once it is this close to the restart position.
BALL_PLACED_TOLERANCE_M = 0.1

# After it was placed, the ball counts as played ("kicked and clearly moves")
# once it is this far from the restart position.
BALL_IN_PLAY_DISTANCE_M = 0.2


def rule_based_restart_step(ball, restart_pos, ball_placed, elapsed_s):
    """Decide one referee frame of a rule-based restart.

    ball, restart_pos: dicts with "x" and "y" in metres.
    ball_placed: True once the ball has reached the restart position.
    elapsed_s: seconds since the whistle.

    Returns (ball_placed, end_reason). end_reason is None while the restart
    goes on, "ball_played" when the ball is in play, "time_limit" when the
    kicking team ran out of time.
    """
    distance = math.hypot(ball["x"] - restart_pos["x"], ball["y"] - restart_pos["y"])
    if not ball_placed and distance <= BALL_PLACED_TOLERANCE_M:
        ball_placed = True
    if ball_placed and distance >= BALL_IN_PLAY_DISTANCE_M:
        return ball_placed, "ball_played"
    if elapsed_s > RESTART_TIME_LIMIT_S:
        return ball_placed, "time_limit"
    return ball_placed, None

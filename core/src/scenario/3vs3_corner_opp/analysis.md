<!--
  Scenario 3vs3_corner_opp: situation-dependent few-shot samples for set pieces
  Author: Donald Richter Donchi, HS Kaiserslautern, R-ZWEI KICKERS
  Version 0.4, 30.12.2026. Board drawn in the format of the scenario catalog.
  Score delta measured in Gazebo: 5 runs without, 5 runs with samples.
-->
# 3vs3_corner_opp

![field diagram](field_diagram.png)

## Start (referee trigger)

The ball starts just behind blue's goal line, wide of the posts, at (-4.6, 2.75).
blue_2 (-4.25, 2.45) is the closest bot, so the referee records blue as the last
toucher. After about 0.5 s the referee whistles `corner_kick_in` for red, places
the ball at the corner flag (-4.3, 2.8) and moves blue_2 2 m away to (-4.02, 0.82).

Rules (HSL rules, §13.1 and §13.3): a corner kick is a direct free kick. Only red
may touch the ball until it is played; blue keeps at least 2 m distance. After the
kick the ball is free. Known limitation: the current referee ends the corner when
a red bot is within 0.3 m of the ball. This is a test artifact and differs from
the rules; the team will adapt it.

![referee trigger: before and after the whistle](field_diagram_whistle.png)

## Expert (Analysis)

Red corner from the corner flag (-4.3, 2.8) in front of blue's goal. red_2
(-3.5, 2.5) takes the corner. red_3 (-3.2, -0.3) is the receiver. The dangerous
pass point is the edge of the penalty area (-2.6, 0.9): the line is free and red_3
can be there after about 2.7 s. Passes in front of the goal (-3.4, 0.4) and to the
near post (-4.1, 1.2) are already blocked by blue_2 at t = 0. From (-2.6, 0.9) red
has no free shot lane at t = 0 (blue_2 and blue_1 stand in front of the goal).
The goalie blue_1 starts at (-4.3, -0.5), behind the goal line, and steps onto
the line at the far post.

Movement and timing (from the whistle, t = 0):

| Bot | From | To | Tempo | Note |
|---|---|---|---|---|
| blue_1 | (-4.3, -0.5) | (-4.0, -0.5) | 0.3 m/s | goalie at the far post, between the posts |
| blue_2 | (-4.02, 0.82) | (-3.15, 1.1) | 0.5 m/s | closes the gap to the ball, target 2.05 m from the ball |
| blue_3 | (-3.7, -0.6) | (-3.15, 0.5) | 0.8 m/s | goal side of the pass point, target 2.57 m from the ball |
| red_2 | (-3.5, 2.5) | run-up (-4.53, 3.06) | assumed | kicks at about 2.9 s |
| red_3 | (-3.2, -0.3) | (-2.6, 0.9) | assumed | ball arrives at about 4.1 s |

## Oracle (Strategy)

Defend the corner: every blue target stays at least 2 m from the ball until it is
played. blue_3 goes to the goal side of the dangerous pass point, blue_2 closes
the gap between ball and goal, blue_1 covers the far post. After the corner kick
the closest blue bot clears the ball out of the penalty area.

```
blue_1 cover the goal line at (-4.0, -0.5)
blue_2 move to (-3.15, 1.1)
blue_3 move to (-3.15, 0.5)
```

## Output to bridge

```
blue_1 move to (-4.0, -0.5)
blue_2 move to (-3.15, 1.1)
blue_3 move to (-3.15, 0.5)
```

## Success in 0-4 s

The referee reports `corner_kick_in` with `restart_team = red`. All blue targets
are at least 2 m from the ball. After the corner kick the ball leaves the penalty
area within 2-3 s; no goal against; the tactical score does not drop strongly.

Verdict as in the scenario catalog: correct = same roles, actions and targets
(within 0.50 m); acceptable = other, but legal and tactically sound solution;
wrong = role, action or target off by more than 0.50 m, missing assignment or
goalie contract broken.

## Score delta

![score chart](score_chart.png)

Tactical score from the kick of the corner to 4 s later (+ = good for blue),
5 Gazebo runs without and 5 runs with the corner samples, 29./30.12.2026,
qwen2.5:3b, num_ctx 8192, referee by the rules (the corner ends when the ball
is played, at most 30 s). Band = min to max of the runs, line = mean; a run
ends at its goal, so later means only count runs without a goal.

| Samples | kick | +1 s | +2 s | +3 s | +4 s |
| --- | --- | --- | --- | --- | --- |
| without | -2.49 | -7.64 | -6.70 | -6.33 | -4.79 |
| with | -2.53 | -2.46 | -1.96 | -2.26 | -2.63 |

Result: clear effect. Without samples the score falls from -2.5 to -7.6 within
1 s after the red kick; with samples it stays near -2.5 for the whole 4 s.
No goal within 4 s; within 15 s red scored once without samples and never
with samples.

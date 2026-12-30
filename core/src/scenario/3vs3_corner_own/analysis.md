<!--
  Scenario 3vs3_corner_own: situation-dependent few-shot samples for set pieces
  Author: Donald Richter Donchi, HS Kaiserslautern, R-ZWEI KICKERS
  Version 0.4, 30.12.2026. Board drawn in the format of the scenario catalog.
  Score delta measured in Gazebo: 5 runs without, 5 runs with samples.
-->
# 3vs3_corner_own

![field diagram](field_diagram.png)

## Start (referee trigger)

The ball starts just behind red's goal line, wide of the posts, at (4.6, 2.75).
red_2 (4.25, 2.45) is the closest bot, so the referee records red as the last
toucher. After about 0.5 s the referee whistles `corner_kick_in` for blue, places
the ball at the corner flag (4.3, 2.8) and moves red_2 2 m away to (4.02, 0.82).

Rules (HSL rules, §13.1): a corner kick is a direct free kick. Only blue may touch
the ball until it is played; after that the ball is free. Known limitation: the
current referee ends the corner when a blue bot is within 0.3 m of the ball.
This is a test artifact and differs from the rules (the corner should end when
the ball is played or the timer runs out). The team will adapt it.

![referee trigger: before and after the whistle](field_diagram_whistle.png)

## Expert (Analysis)

Own corner from the corner flag (4.3, 2.8). blue_2 (3.5, 2.5) is the closest blue
bot and takes the corner. Three red bots stand in front of the goal: red_2
(4.02, 0.82) and red_3 (4.2, 0.3) block the near post, the goalie red_1
(4.3, -0.6) stands at the far post. A cross to the near post (3.9, 1.3) is lost.
The far side is open: the line from the ball to (2.6, -0.8) is free (red_2 0.59 m,
red_3 0.98 m from the line). blue_3 (2.4, -1.6) needs about 1.6 s to get there.
There is no free shot lane at t = 0 (red_1 and red_3 stand in front of the goal);
the chance comes when red_3 steps out.

Movement and timing (from the whistle, t = 0):

| Bot | From | To | Tempo | Note |
|---|---|---|---|---|
| blue_2 | (3.5, 2.5) | run-up (4.45, 3.12) | 0.8 m/s | approaches the ball from behind (restart exception), kicks at about 2.7 s after 1 s yaw |
| blue_3 | (2.4, -1.6) | (2.6, -0.8) | 0.5 m/s | starts at the whistle, ready after about 1.6 s |
| blue_1 | (-4.0, 0.0) | (-4.0, 0.85) | 0.3 m/s | goalie follows the ball side, stays between the posts |
| ball | (4.3, 2.8) | (2.6, -0.8) | fast | arrives at about 4.7 s |

## Oracle (Strategy)

Long corner away from the crowded near post: blue_2 plays the ball to the open far
side, blue_3 runs into the pass point at the same time and shoots next cycle.
blue_1 covers the goal line on the ball's side.

```
blue_1 cover the goal line at (-4.0, 0.85)
blue_2 pass to (2.6, -0.8)
blue_3 move to (2.6, -0.8)
```

## Output to bridge

```
blue_1 move to (-4.0, 0.85)
blue_2 pass to (2.6, -0.8)
blue_3 move to (2.6, -0.8)
```

## Success in 0-4 s

The referee reports `corner_kick_in` with `restart_team = blue`. blue_2 kicks toward
(2.6, -0.8) and blue_3 is there before red closes the line. Tactical score rises
(delta after 4 s > 0); shot or goal; no red counter-attack.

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
| without | +5.96 | +3.45 | +6.42 | +7.35 | +7.35 |
| with | +5.95 | +4.33 | +7.03 | +7.31 | +7.36 |

Result: hardly any difference. With samples the mean is 0.6 to 0.9 higher
1-2 s after the kick; both series end near +7.4. Goals for blue within 4 s:
2 without, 1 with samples.

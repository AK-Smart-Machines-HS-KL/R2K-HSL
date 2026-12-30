<!--
  Scenario 3vs3_shortcorner_own: situation-dependent few-shot samples for set pieces
  Author: Donald Richter Donchi, HS Kaiserslautern, R-ZWEI KICKERS
  Version 0.4, 30.12.2026. Board drawn in the format of the scenario catalog.
  Score delta measured in Gazebo: 5 runs without, 5 runs with samples.
  Generalisation test: this layout must not appear in any few-shot sample.
-->
# 3vs3_shortcorner_own

![field diagram](field_diagram.png)

## Start (referee trigger)

The ball starts just behind red's goal line, wide of the posts, at (4.6, 2.75).
red_2 (4.0, 2.6) is the closest bot, so the referee records red as the last
toucher. After about 0.5 s the referee whistles `corner_kick_in` for blue, places
the ball at the corner flag (4.3, 2.8) and moves red_2 2 m away to (2.64, 1.69).

Rules (HSL rules, §13.1): a corner kick is a direct free kick. Only blue may touch
the ball until it is played; after that the ball is free. Known limitation: the
current referee ends the corner when a blue bot is within 0.3 m of the ball.
This is a test artifact and differs from the rules; the team will adapt it.

![referee trigger: before and after the whistle](field_diagram_whistle.png)

## Expert (Analysis)

Same corner as `3vs3_corner_own`, but now the near post is free and the far side
is blocked. blue_2 (3.5, 2.5) takes the corner. blue_3 (3.9, 1.3) already stands
at the near post and needs only about 1.0 s to reach (3.95, 1.6). The ball path
is short (1.25 m), so red has little time: red_2 comes from behind, the goalie
red_1 moves to the near post. The long corner to (2.9, -1.0) is blocked by red_3
(0.31 m from the line). From (3.95, 1.6) the shot lane to (4.5, 0.4) is free at
t = 0: this is the chance.

Movement and timing (from the whistle, t = 0):

| Bot | From | To | Tempo | Note |
|---|---|---|---|---|
| blue_2 | (3.5, 2.5) | run-up (4.4, 3.14) | 0.8 m/s | approaches the ball from behind (restart exception), kicks at about 2.7 s |
| blue_3 | (3.9, 1.3) | (3.95, 1.6) | 0.3 m/s | ready after about 1.0 s |
| blue_1 | (-4.0, 0.0) | (-4.0, 0.85) | 0.3 m/s | goalie follows the ball side, stays between the posts |
| ball | (4.3, 2.8) | (3.95, 1.6) | slow | arrives at about 3.9 s |

## Oracle (Strategy)

Short corner: blue_2 plays the ball to blue_3 at the free near post. blue_3 holds
the receiving spot and shoots next cycle through the free lane to (4.5, 0.4).
blue_1 covers the goal line on the ball's side.

```
blue_1 cover the goal line at (-4.0, 0.85)
blue_2 pass to (3.95, 1.6)
blue_3 move to (3.95, 1.6)
```

## Output to bridge

```
blue_1 move to (-4.0, 0.85)
blue_2 pass to (3.95, 1.6)
blue_3 move to (3.95, 1.6)
```

## Success in 0-4 s

The model chooses the short corner (target at the near post). blue_3 shoots
through the free lane to (4.5, 0.4). Tactical score rises (delta after 4 s > 0);
shot or goal. If the model still chooses the long corner, this points to weak
generalisation or a wrong reading of the situation; the analysis line in the
answer shows which.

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
| without | +5.17 | +5.21 | +4.38 | +4.27 | +3.98 |
| with | +5.16 | +6.08 | +6.15 | +6.08 | +4.65 |

Result: with samples the mean is 0.9 to 1.8 higher 1-3 s after the kick, and
blue scored twice within 4 s (once without samples). This is not yet proof of
generalisation: in the Phase 1 text test the AI did not choose the short
corner for this layout in any of 5 answers.

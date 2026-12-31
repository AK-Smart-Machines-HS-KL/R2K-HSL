<!--
  Taktiktafel 3vs3_kickin_opp · Projekt B2 (Situationsabhaengige Few-Shot-Samples)
  Autor: Donald Richter Donchi · HS Kaiserslautern, R-ZWEI KICKERS
  Version 0.3 · 31.12.2026 · ohne Samples gemessen, mit Samples offen
  0.1  Startaufstellung mit Referee-Ausloeser, Expert/Oracle
  0.2  Score-Abschnitt auf 'pending'; Korrekturen nach Pruefung vom 17.12.2026
  0.3  31.12.2026: Referee-Text nach ccdba1e; Messung ohne Samples
-->
# 3vs3_kickin_opp

![field diagram](field_diagram.png)

## Start (referee trigger)

The ball starts just behind the left sideline at (-1.5, 3.15). blue_2 (-1.3, 2.7) is the closest bot (0.49 m), so the referee records blue as the last toucher. After about 0.5 s (5 frames) the referee whistles `ball_out` for red, places the ball on the sideline at (-1.5, 3.0), moves blue_2 2 m inward to (-1.3, 0.9) and freezes blue until the ball is played. Since commit ccdba1e the kick-in ends by the restart rules like the corner kick: when the ball has moved 0.2 m from the restart spot (ball played), or after 30 s (`RESTART_TIME_LIMIT_S`).

![after whistle](field_diagram_whistle.png)

## Expert (Analysis)

Red kick-in on the left sideline at (-1.5, 3.0) in blue's half. red_2 (-0.5, 2.4) takes the kick-in, 1.2 m from the ball. red_3 (-2.6, 1.2) waits in front of blue's goal area. blue_2 (-1.3, 0.9) stands 2.1 m from the ball, blue_3 (-3.0, 0.8) is goal-side of red_3, blue_1 (-4.2, 0.3) is in goal.

## Oracle (Strategy)

Defend the kick-in: every blue bot stays at least 2 m from the ball until it is played (rule book: 0.75 m; 2 m is the planned safety distance). blue_2 blocks the way to the goal, blue_3 marks red_3 goal-side, blue_1 covers the goal line. After the kick-in the closest blue bot wins the ball and clears it.

```
blue_1 cover the goal line at (-4.0, 0.9)
blue_2 move to (-1.3, 0.9)
blue_3 move to (-3.0, 0.8)
```

## Output to bridge

```
blue_1 move to (-4.0, 0.9)
blue_2 move to (-1.3, 0.9)
blue_3 move to (-3.0, 0.8)
```

## Success in 0-4 s

No blue bot closer than 2 m to the ball before the kick-in; no goal for red; blue wins the ball or the ball leaves blue's half within 4 s.

## Measurement without samples (2026-12-31)

5 runs of 60 s, qwen2.5:3b, `--explain`, commit ccdba1e. In every run the referee whistled `ball_out` for red with the ball on the sideline at (-1.5, 3.0). Red never played the ball: the kick-in ended by the 30 s limit in 4 runs and after 26.7 s in one. In the first run blue_3 moved to (-3.08, 3.10), 1.6 m from the ball, so without samples blue did not keep the planned 2 m distance. Runs: `3vs3_kickin_opp_strat_aggro_20261231_081453`, `_081613`, `_081733`, `_081854`, `_082014`.

Limit: in the simulation the red taker (team code `rule_evaluator_red.py`, outside project B2) stops at its approach point 0.6 m behind the ball and does not kick. Blue's defence is therefore judged from the target positions in the AI's answer (JSON), not from a played kick-in.

## Score delta

Evaluation pending. Score charts will be generated from recorded simulation
traces (`world_trace`) after the baseline and few-shot runs.

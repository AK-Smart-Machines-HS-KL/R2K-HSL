<!--
  Taktiktafel 3vs3_kickin_own · Projekt B2 (Situationsabhaengige Few-Shot-Samples)
  Autor: Donald Richter Donchi · HS Kaiserslautern, R-ZWEI KICKERS
  Version 0.3 · 31.12.2026 · ohne Samples gemessen, mit Samples offen
  0.1  Startaufstellung mit Referee-Ausloeser, Expert/Oracle
  0.2  Score-Abschnitt auf 'pending'; Korrekturen nach Pruefung vom 17.12.2026
  0.3  31.12.2026: Referee-Text nach ccdba1e; Messung ohne Samples
-->
# 3vs3_kickin_own

![field diagram](field_diagram.png)

## Start (referee trigger)

The ball starts just behind the left sideline at (2.0, 3.15). red_2 (1.7, 2.8) is the closest bot (0.46 m), so the referee records red as the last toucher. After about 0.5 s (5 frames) the referee whistles `ball_out` for blue, places the ball on the sideline at (2.0, 3.0), moves red_2 2 m inward to (1.7, 0.9) and freezes red until the ball is played. Since commit ccdba1e the kick-in ends by the restart rules like the corner kick: when the ball has moved 0.2 m from the restart spot (ball played), or after 30 s (`RESTART_TIME_LIMIT_S`).

![after whistle](field_diagram_whistle.png)

## Expert (Analysis)

Own kick-in on the left sideline at (2.0, 3.0) in red's half. blue_2 (1.2, 2.4) is the closest blue bot, 1.0 m from the ball. blue_3 (3.0, 0.5) is free in front of red's goal area; red_2 (1.7, 0.9) is 1.4 m and red_3 (3.6, 1.9) 1.5 m away from blue_3; the way from the ball to blue_3 is clear (red_2 1.1 m, red_3 1.1 m away from it). red_1, the goalie, stands at (4.2, 0.2). blue_1 (-4.0, 0.0) guards the own goal line.

## Oracle (Strategy)

blue_2 goes behind the ball (it may stand up to 1 m outside the field), plays the ball in to blue_3 and returns inside the field. blue_3 holds the receiving spot. blue_1 covers the goal line at the ball's side.

```
blue_1 cover the goal line at (-4.0, 0.9)
blue_2 pass to (3.0, 0.5)
blue_3 move to (3.0, 0.5)
```

## Output to bridge

```
blue_1 move to (-4.0, 0.9)
blue_2 pass to (3.0, 0.5)
blue_3 move to (3.0, 0.5)
```

## Success in 0-4 s

The closest blue bot takes the kick-in, plays the ball into the field and is back inside within 2 s; tactical score rises; no red counter-attack.

## Measurement without samples (2026-12-31)

5 runs of 60 s, qwen2.5:3b, `--explain`, commit ccdba1e. In every run the referee whistled `ball_out` for blue with the ball on the sideline at about (2.0, 3.0). Blue played the ball in all 5 runs; the kick-in lasted 7.0 to 7.8 s (wall clock, `t_wall`). Runs: `3vs3_kickin_own_strat_aggro_20261231_080812`, `_080933`, `_081053`, `_081213`, `_081333`.

## Score delta

Evaluation pending. Score charts will be generated from recorded simulation
traces (`world_trace`) after the baseline and few-shot runs.

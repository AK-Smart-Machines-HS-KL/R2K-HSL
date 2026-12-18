<!--
  Taktiktafel 3vs3_corner_opp · Projekt B2 (Situationsabhaengige Few-Shot-Samples)
  Autor: Donald Richter Donchi · HS Kaiserslautern, R-ZWEI KICKERS
  Version 0.2 · 17.12.2026 · Entwurf, noch nicht im Simulator gemessen
  0.1  Startaufstellung mit Referee-Ausloeser, Expert/Oracle fuer Abwehr
  0.2  Score-Abschnitt auf 'pending'; Korrekturen nach Pruefung vom 17.12.2026
-->
# 3vs3_corner_opp

![field diagram](field_diagram.png)

## Start (referee trigger)

The ball starts just behind blue's goal line, wide of the posts, at (-4.6, 2.75).
blue_2 (-4.25, 2.45) is the closest bot (0.46 m), so the referee records blue as
the last toucher. After about 0.5 s (5 frames) the referee whistles
`corner_kick_in` for red, places the ball at the corner flag (-4.3, 2.8), moves
blue_2 2 m away to about (-4.0, 0.8) and freezes blue for up to 5 s. The corner
ends when a red bot is within 0.3 m of the ball, or after 5 s.

![after whistle](field_diagram_whistle.png)

## Expert (Analysis)

Red corner from the corner flag (-4.3, 2.8) in front of blue's goal. red_2
(-3.5, 2.5) is the corner taker, 0.85 m from the ball. red_3 (-3.2, -0.3) waits
in front of the far post. blue_2 (-4.0, 0.8) stands at the near post, about 2.0 m
from the ball (2.02 m, centre to centre). blue_1, the goalie, covers the far post at (-4.3, -0.5). blue_3
(-3.7, -0.6) is goal-side of red_3, 0.6 m away.

## Oracle (Strategy)

Defend the corner: every blue bot stays at least 2 m from the ball until it is
played. blue_2 holds the near post, blue_1 covers the far post, blue_3 marks red_3
goal-side. After the corner kick the closest blue bot clears the ball out of the
goal area.

```
blue_1 cover the goal line at (-4.0, -0.5)
blue_2 move to (-4.0, 0.8)
blue_3 move to (-3.7, -0.6)
```

## Output to bridge

```
blue_1 move to (-4.0, -0.5)
blue_2 move to (-4.0, 0.8)
blue_3 move to (-3.7, -0.6)
```

## Success in 0-4 s

Within 2-3 s after the corner kick the ball leaves blue's goal area; no goal for
red; no blue bot closer than 2 m to the ball before the kick.

## Score delta

Evaluation pending. Score charts will be generated from recorded simulation
traces (`world_trace`) after the baseline and few-shot runs.

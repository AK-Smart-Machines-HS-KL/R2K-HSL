<!--
  Taktiktafel 3vs3_corner_own · Projekt B2 (Situationsabhaengige Few-Shot-Samples)
  Autor: Donald Richter Donchi · HS Kaiserslautern, R-ZWEI KICKERS
  Version 0.2 · 17.12.2026 · Entwurf, noch nicht im Simulator gemessen
  0.1  Startaufstellung mit Referee-Ausloeser, Expert/Oracle fuer lange Ecke
  0.2  Score-Abschnitt auf 'pending'; Korrekturen nach Pruefung vom 17.12.2026
-->
# 3vs3_corner_own

![field diagram](field_diagram.png)

## Start (referee trigger)

The ball starts just behind red's goal line, wide of the posts, at (4.6, 2.75).
red_2 (4.25, 2.45) is the closest bot (0.46 m), so the referee records red as the
last toucher. After about 0.5 s (5 frames) the referee whistles `corner_kick_in`
for blue, places the ball at the corner flag (4.3, 2.8), moves red_2 2 m away to
about (4.0, 0.8) and freezes red for up to 5 s. The corner ends when a blue bot is
within 0.3 m of the ball, or after 5 s.

![after whistle](field_diagram_whistle.png)

## Expert (Analysis)

Own corner from the left corner flag (4.3, 2.8). blue_2 (3.5, 2.5) is the corner
taker, 0.85 m from the ball. The near post (4.5, 0.9) is crowded: red_2 (4.0, 0.8)
and red_3 (4.2, 0.3) stand in front of it. red_1, the goalie, covers the far post at
(4.3, -0.6). blue_3 (2.4, -1.6) is free on the far side, 2.2 m from red_1 and
2.6 m from red_3. The way from the ball to blue_3 is clear: red_2 is 0.5 m,
red_3 0.9 m and red_1 1.4 m away from it. blue_1 (-4.0, 0.0) guards the own goal line.

## Oracle (Strategy)

Long corner: blue_2 plays the ball from the flag to blue_3 on the far side, away
from the crowded near post. blue_3 holds the receiving spot and shoots next cycle.
blue_1 covers the goal line at the ball's side.

```
blue_1 cover the goal line at (-4.0, 0.9)
blue_2 pass to (2.4, -1.6)
blue_3 move to (2.4, -1.6)
```

## Output to bridge

```
blue_1 move to (-4.0, 0.9)
blue_2 pass to (2.4, -1.6)
blue_3 move to (2.4, -1.6)
```

## Success in 0-4 s

Tactical score rises; blue_3 receives the ball or shoots; no red counter-attack.

## Score delta

Evaluation pending. Score charts will be generated from recorded simulation
traces (`world_trace`) after the baseline and few-shot runs.

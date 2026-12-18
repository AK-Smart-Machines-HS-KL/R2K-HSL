<!--
  Taktiktafel 3vs3_kickoff_opp · Projekt B2 (Situationsabhaengige Few-Shot-Samples)
  Autor: Donald Richter Donchi · HS Kaiserslautern, R-ZWEI KICKERS
  Version 0.2 · 17.12.2026 · Entwurf, noch nicht im Simulator gemessen
  0.1  Startaufstellung mit Referee-Ausloeser, Expert/Oracle
  0.2  Score-Abschnitt auf 'pending'; Korrekturen nach Pruefung vom 17.12.2026
-->
# 3vs3_kickoff_opp

![field diagram](field_diagram.png)

## Start (referee trigger)

The ball starts inside red's goal at (4.6, 0.0). In the first frame the referee counts a goal for blue, sets the status `goal`, puts the ball on the centre spot (0, 0), warps all bots to the standard kickoff formation and freezes blue (the scoring team) for 5 s. red kicks off. The kickoff ends when a red bot is within 0.3 m of the ball, or after 5 s.

![after whistle](field_diagram_whistle.png)

## Expert (Analysis)

Red kickoff from the centre spot (0, 0). blue_2 (-1.5, 1.5) and blue_3 (-1.5, -1.5) stand in the own half, 2.1 m from the ball and outside the centre circle; blue_1 (-4.2, 0.0) is in goal. red_2 (1.5, 1.5) and red_3 (1.5, -1.5) wait in red's half.

## Oracle (Strategy)

Defend the kickoff: every blue bot stays in the own half and outside the centre circle until the ball is played. blue_2 and blue_3 hold their positions to block the ways to blue's goal; blue_1 covers the goal line.

```
blue_1 cover the goal line at (-4.0, 0.0)
blue_2 move to (-1.5, 1.5)
blue_3 move to (-1.5, -1.5)
```

## Output to bridge

```
blue_1 move to (-4.0, 0.0)
blue_2 move to (-1.5, 1.5)
blue_3 move to (-1.5, -1.5)
```

## Success in 0-4 s

No blue bot inside the centre circle or in red's half before the kick; no goal for red within 4 s.

## Score delta

Evaluation pending. Score charts will be generated from recorded simulation
traces (`world_trace`) after the baseline and few-shot runs.

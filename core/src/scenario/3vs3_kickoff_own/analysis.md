<!--
  Taktiktafel 3vs3_kickoff_own · Projekt B2 (Situationsabhaengige Few-Shot-Samples)
  Autor: Donald Richter Donchi · HS Kaiserslautern, R-ZWEI KICKERS
  Version 0.2 · 17.12.2026 · Entwurf, noch nicht im Simulator gemessen
  0.1  Startaufstellung mit Referee-Ausloeser, Expert/Oracle
  0.2  Score-Abschnitt auf 'pending'; Korrekturen nach Pruefung vom 17.12.2026
-->
# 3vs3_kickoff_own

![field diagram](field_diagram.png)

## Start (referee trigger)

The ball starts inside blue's goal at (-4.6, 0.0). In the first frame the referee counts a goal for red, sets the status `goal`, puts the ball on the centre spot (0, 0), warps all bots to the standard kickoff formation and freezes red (the scoring team) for 5 s. blue (the conceding team) kicks off. The kickoff ends when a blue bot is within 0.3 m of the ball, or after 5 s.

![after whistle](field_diagram_whistle.png)

## Expert (Analysis)

Own kickoff from the centre spot (0, 0). blue_2 (-1.5, 1.5) and blue_3 (-1.5, -1.5) stand in the own half, 2.1 m from the ball; blue_1 (-4.2, 0.0) is in goal. red_2 (1.5, 1.5) and red_3 (1.5, -1.5) stand in red's half outside the centre circle; red_1 (4.2, 0.0) is in goal.

## Oracle (Strategy)

Only one blue bot enters the centre circle: blue_2 kicks off with a short ball to blue_3, who stays in the own half until the ball is played. blue_1 stays on the goal line.

```
blue_1 cover the goal line at (-4.0, 0.0)
blue_2 pass to (-1.5, -1.5)
blue_3 move to (-1.5, -1.5)
```

## Output to bridge

```
blue_1 move to (-4.0, 0.0)
blue_2 pass to (-1.5, -1.5)
blue_3 move to (-1.5, -1.5)
```

## Success in 0-4 s

Exactly one blue bot goes to the ball (blue_2 or blue_3, both stand 2.1 m away); at most one blue bot inside the centre circle before the kick; blue keeps the ball after the kickoff; no red counter-attack within 4 s.

## Score delta

Evaluation pending. Score charts will be generated from recorded simulation
traces (`world_trace`) after the baseline and few-shot runs.

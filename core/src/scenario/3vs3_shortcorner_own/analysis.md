<!--
  Taktiktafel 3vs3_shortcorner_own · Projekt B2 (Situationsabhaengige Few-Shot-Samples)
  Autor: Donald Richter Donchi · HS Kaiserslautern, R-ZWEI KICKERS
  Version 0.2 · 17.12.2026 · Entwurf, noch nicht im Simulator gemessen
  0.1  Verallgemeinerungstest: gleiche Ecke wie 3vs3_corner_own, aber naher Pfosten frei
  0.2  Score-Abschnitt auf 'pending'; Korrekturen nach Pruefung vom 17.12.2026
  Hinweis: Diese Aufstellung darf in keinem Few-Shot-Sample vorkommen.
-->
# 3vs3_shortcorner_own

![field diagram](field_diagram.png)

## Start (referee trigger)

The ball starts just behind red's goal line, wide of the posts, at (4.6, 2.75).
red_2 (4.0, 2.6) is the closest bot (0.62 m), so the referee records red as the
last toucher. After about 0.5 s (5 frames) the referee whistles `corner_kick_in`
for blue, places the ball at the corner flag (4.3, 2.8), moves red_2 2 m away to
about (2.6, 1.7) and freezes red for up to 5 s. The corner ends when a blue bot is
within 0.3 m of the ball, or after 5 s.

![after whistle](field_diagram_whistle.png)

## Expert (Analysis)

Own corner from the left corner flag (4.3, 2.8). blue_2 (3.5, 2.5) is the corner
taker, 0.85 m from the ball. The near post (4.5, 0.9) is free: blue_3 (3.9, 1.3)
stands there, 1.4 m from red_2 (2.6, 1.7), 1.9 m from the goalie red_1 (4.3, -0.6)
and 2.2 m from red_3 (3.3, -0.8). The far side is covered by red_1 and red_3.
blue_1 (-4.0, 0.0) guards the own goal line.

## Oracle (Strategy)

Short corner: blue_2 plays the ball from the flag to blue_3 at the near post.
blue_3 holds the receiving spot and shoots next cycle. blue_1 covers the goal line
at the ball's side.

```
blue_1 cover the goal line at (-4.0, 0.9)
blue_2 pass to (3.9, 1.3)
blue_3 move to (3.9, 1.3)
```

## Output to bridge

```
blue_1 move to (-4.0, 0.9)
blue_2 pass to (3.9, 1.3)
blue_3 move to (3.9, 1.3)
```

## Success in 0-4 s

The AI chooses the short corner (target near the near post), although no sample
shows this layout. If it still chooses the long corner, this may indicate limited
generalisation or a wrong reading of the situation; the analysis text of the answer
shows which. Tactical score rises; blue_3 receives the ball or shoots.

## Score delta

Evaluation pending. Score charts will be generated from recorded simulation
traces (`world_trace`) after the baseline and few-shot runs.

# Taktiktafeln Standardsituationen 3 gegen 3 – Anleitung (Entwurf 0.1, 17.12.2026)

## 1. Dateien ablegen
Alle sieben Ordner nach `core/src/scenario/` kopieren: Ecke `3vs3_corner_own`, `3vs3_corner_opp`, `3vs3_shortcorner_own`; Einwurf `3vs3_kickin_own`, `3vs3_kickin_opp`; Anstoß `3vs3_kickoff_own`, `3vs3_kickoff_opp`.
Den Namen nicht ändern: `scenario_name` in `scenario.json` muss gleich dem Ordnernamen sein.

## 2. Bild der Taktiktafel neu erzeugen (zur Kontrolle)
```
cd ~/R2K-HSL/core/src
python3 tools/gen_field_diagrams.py --scenario 3vs3_corner_own --output-dir scenario/3vs3_corner_own
python3 tools/gen_field_diagrams.py --scenario 3vs3_corner_opp --output-dir scenario/3vs3_corner_opp
```
Das Tool legt das Bild als `<Szenario>_field_diagram.png` ab. Benenne es in `field_diagram.png` um.
`field_diagram_whistle.png` zeigt die Lage nach dem Pfiff (Ball an der Eckfahne). Dieses Bild kommt in Trello.

## 3. Ecke im Simulator starten (ein Lauf)
```
cd ~/R2K-HSL/core
./launch_r2k.sh --scenario 3vs3_corner_own --relay sim_only --model qwen2.5:3b --explain
```
Im Visualizer unter „Referee Decisions“ muss nach etwa 0,5 s `CORNER: Blue` erscheinen
(bei `3vs3_corner_opp`: `CORNER: Red`). Beim Einwurf erscheint `BALL OUT` mit Einwurf für das richtige Team, beim Anstoß `GOAL` und `KICKOFF`. Erscheint stattdessen `GOAL KICK`, hat der falsche
Roboter den Ball zuletzt berührt. Notiere das als Befund.

## 4. Fünf Läufe und Score-Verlauf
Pro Variante fünf Läufe, z. B. mit `--headless --duration 20`.
Die Traces landen in `core/src/logs/world_trace_3vs3_corner_own_*.jsonl`. Danach:
```
cd ~/R2K-HSL/core
python3 tools/gen_score_chart.py --scenario 3vs3_corner_own --ensemble
```
Wichtig für den Vergleich ohne/mit Samples: Das Tool nimmt die fünf neuesten Traces des Szenarios.
- Zuerst fünf Läufe **ohne** deine Samples, dann Chart erzeugen und in `score_chart_ohne.png` umbenennen.
- Diese Traces in einen Unterordner verschieben, z. B. `logs/b2_ohne/`.
- Dann fünf Läufe **mit** deinen Samples und Chart erneut erzeugen (`score_chart.png`).

## 5. Was du am Donnerstag zeigst
- `field_diagram_whistle.png` (eigene und gegnerische Ecke)
- mindestens einen echten Lauf je Ecke: Run-ID und Referee-Meldung
- Score-Verlauf, falls fünf Läufe geschafft sind; sonst ehrlich: Latenz deines Rechners als Grenze

## Hinweis Anstoß
Die Anstoß-Tafeln sind erst messbar, wenn der Evaluator beim Status `goal` die Anstoß-Fragmente lädt (Karte 2). `gen_score_chart.py` schneidet die Kurve beim Tor ab; den Score ab dem Anstoßpfiff werte ich mit einem eigenen Skript aus `world_trace` aus.

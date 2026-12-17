# Gazebo → MuJoCo: kurze Rückschau

Stand: 2026-12-16 · Kontext: K1 (22 DoF) in Gazebo Sim / ROS 2 Humble, Ziel war Kopfschütteln per `joint_trajectory_controller` und freies Bewegen des Roboters.

## Kurzfazit

Gazebo war **nicht grundsätzlich defekt**. Der Kopfschüttel-Mechanismus wurde headless reproduziert und funktionierte (Kopf-Yaw ±0.74 rad, entspricht ca. ±42° in der Gazebo-Pose). Die Schwierigkeiten lagen in der ROS-2-Control-Integration und der fragilen Start-/Debug-Prozedur, nicht an URDF oder Physik. Der Wechsel zu MuJoCo ist eine pragmatische Entscheidung für einen kürzeren Test-Loop, kein Urteil über Gazebo als Simulator.

## Beobachtete Ursachen

1. **Controller-Parameter wirkten nicht.** In `controller_soft.yaml` stand der Block `ign_ros2_control:`; der tatsächliche Node heißt aber `gz_ros2_control`. Dadurch wurde `position_proportional_gain: 50.0` nie gesetzt und blieb auf dem Default `0.1` – der Kopf bewegte sich kaum bzw. stark verzögert.
2. **`/clock` hatte keinen Publisher.** Sim-Zeit und Antwortzeiten waren dadurch nicht verlässlich synchron; `use_sim_time`-Konsumenten liefen ins Leere.
3. **`/joint_states`-Reihenfolge war vertauscht.** `aahead_yaw_joint` lag an Index 16 statt an erwarteter Stelle. Indexbasierte Steuerung schrieb auf falsche Gelenke; man muss über `msg.name` zuordnen.
4. **Fragile Startreihenfolge.** `robot_state_publisher` muss vor dem Spawn laufen, `gz_ros2_control` holt das URDF aus dem Parameter `/robot_state_publisher:robot_description`; Gazebo muss mit `-r` laufen; Controller müssen explizit `active` sein; alte Prozesse (`ign gazebo`, `robot_state_publisher`, `gz_ros2_control`) blockieren den Controller-Manager („waiting for service“). Ohne `allow_partial_joints_goal: true` werden Teilgelenk-Trajektorien mit `INVALID_GOAL` abgelehnt.
5. **Headless vs. GUI.** Reproduktion gelang headless, im GUI-Betrieb gab es zusätzliche Timing-/Zustandsunterschiede.

## Warum MuJoCo jetzt besser passt

- Ein MJCF/URDF-Modell + Python-API; kein Controller-Manager, kein Plugin-Namensraum, kein Clock-/Topic-Geflecht.
- Direkter Zugriff auf `qpos`, `qvel`, `ctrl`, `xfrc_applied` im selben Prozess – Änderungen sind sofort sichtbar, Fehlersuche ist ein Skript statt mehrerer Terminals.
- Reproduzierbares headless Testen mit derselben Modell-Datei wie im Viewer.

## Wie es weitergeht

Gazebo bleibt für ROS-2-nahe Simulation (Topics, `ros2_control`, Multi-Node) verfügbar; die gefundenen Punkte (Node-Name `gz_ros2_control`, Namens-Mapping der Joint-States, `/clock`) sind dokumentiert und wären bei einer Rückkehr schnell behoben. Für den aktuellen K1-Controller (WASD in MuJoCo, siehe `mujoco_wasd/README.md`) ist MuJoCo die schnellere Arbeitsumgebung.

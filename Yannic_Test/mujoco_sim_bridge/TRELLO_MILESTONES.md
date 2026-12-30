# Trello-Meilensteine — K1 in MuJoCo (`Yannic_Test/mujoco_sim_bridge`)

Spalten-Vorschlag: `Backlog → To Do → In Progress → Review → Done`
Labels: `sim-bridge`, `ros2`, `mujoco`, `doku`, `blocker`

## M1 — Interface-Vertrag & Unterlagen (Status: DONE)
**Ziel:** Klar haben, wie Board und Sim-Firmware reden, und alle Dateien beisammen.
- [x] `board_node.py`-Protokoll ausgewertet (Topics, RPC, QoS, Modi)
- [x] Beispiel-Output von Dennis eingearbeitet (`/low_state`, `/fall_down`)
- [x] URDF + `meshes/` nach `Yannic_Test/mujoco_sim_bridge/model/` kopiert
- [x] `sim_interface_spec.md` geschrieben
- [x] Geklaert: "K12" = Booster K1, 22 DOF
**DoD:** Spec-Datei vollstaendig, offene Punkte darin markiert. (ERFUELLT)

## M2 — MuJoCo-Modell aus der URDF (Status: DONE)
**Ziel:** Lauffaehiges MJCF, das zur Walk-Policy passt.
- [x] URDF → MJCF Konverter (`tools/urdf_to_mjcf.py`) — inkl. freejoint (URDF-world_joint war auskommentiert), fullinertia, 22 Motoren
- [x] `model/k1_mujoco.xml` erzeugt (nq=29, nv=28, nu=22, 22 Hinge, 22 Motoren, Boden)
- [x] `tools/check_model.py` (Masse 19.67 kg, Root-Hoehe 0.5183 m) — laeuft auch in WSL (MuJoCo 3.17.0)
- [x] Walk-ONNX-Policy steht stabil (4 s, cmd=0)
- [ ] Nacharbeit bei Bedarf: Damping/Armature-Annahmen pruefen, Kollisionsmeshes auf `*_Collision.STL` umstellen
**DoD:** Modell laedt, Policy steht stabil. (ERFUELLT)

## M3 — Laufumgebung & Setup (Status: DONE)
**Ziel:** Laufumgebung steht fest.
- [x] Entscheiden: **WSL Ubuntu 22.04 auf dem PC** (Standard im Projekt: Linux Ubuntu 22.04) — ROS 2 Humble vorhanden, rclpy ok
- [x] MuJoCo im Zielsystem: **3.17.0** (WSL, Python 3.10.12) — Modell-Check laeuft; Windows-PC: 4.2.0 (nur zum Entwickeln)
- [x] Zielpfad / Ordnerstruktur bestaetigt: `Yannic_Test/mujoco_sim_bridge/` (nichts in `core/`/`utils/`/`poc/` geaendert)
- [x] Entscheiden: **headless** (Node publiziert Topics; `mujoco.viewer` optional spaeter via WSLg)
- [x] Publishrate `/low_state`: **Default 100 Hz**, per `--low-state-hz` einstellbar; Physik 200 Hz (`timestep=0.005`)
- [x] `onnxruntime` in WSL nachinstalliert (`pip install --user onnxruntime` -> 1.23.2)
- [x] ROS-2-Msg-Pakete in eigenem Overlay-Workspace `Yannic_Test/mujoco_sim_bridge/ros2_ws` gebaut
      (`booster_msgs` inkl. fehlender `RpcRespMsg.msg`, `booster_ros2_interface` -> Package `booster_interface`)
**DoD:** 4 Entscheidungen notiert, Msg-Pakete importierbar, onnxruntime verfuegbar. (ERFUELLT)

## M4 — ROS-2-Bridge-Node (`sim_board_node.py`) (Status: DONE)
**Ziel:** Die Sim-Firmware, die `board_node.py` bedienen kann.
- [x] Physik-Loop (200 Hz Physik / `timestep=0.005`, 50 Hz LowCmd/Policy-Takt) in den Node heben (`sim_core.py` + Thread)
- [x] Sub `/joint_ctrl` (LowCmd, nur `CMD_TYPE_SERIAL`) → PD-Torque in MuJoCo (nur in Custom)
- [x] Pub `/low_state` (LowState, 22 Eintraege parallel/serial, RELIABLE/TRANSIENT_LOCAL, 100 Hz)
- [x] Pub `/fall_down` (aus roll/pitch/z abgeleitet, Event) + `/odometer_state` (10 Hz) + `/sim/reset` Service
- [x] Sub `/LocoApiTopicReq` + Pub `/LocoApiTopicResp` (uuid echo, `header.status` 0/1): ChangeMode 2000, GetMode 2017,
      GetStatus 2018, GetRobotInfo 2022; unbekannt/GetUp -> status 1
- [x] Mode-State-Machine: Damping / Prepare (`body_control=2`) / Walking / Custom; Damping→Custom ablehnen;
      Prepare/Custom nur aufrecht; Custom→Damping immer
- [x] Virtueller Test-Stand (`stand_weld`) fuer `--stand-secured`: haelt Prepare + Custom-Interpolation, loest nach 1.05 s
      (Policy-Start); `--no-stand` fuer Fall-Tests
- [x] Test-Skripte: `tests/test_sim_core.py` (offline) + `tests/test_bridge_ros.py` (ROS-Protokoll)
**DoD:** Board-Node verbindet sich, GetStatus plausibel, LowState fliesst mit korrekter Rate. (ERFUELLT)

## M5 — Closed Loop mit Board + GUI 8077 (Status: DONE)
**Ziel:** Der echte `board_node.py` steuert den Sim-K1.
- [x] `board_node.py` unveraendert gegen die Bridge starten (WSL, `--stand-secured`, HTTP 8077)
- [x] LOAD Walk -> ARM -> PLAY per HTTP-API (Smoke-Test 2026-12-27): PLAYING erreicht, roll +0.003 / pitch +0.042, fall 0
- [x] Teleop `w` per HTTP-API: bleibt PLAYING, aufrecht (vx=0.8 in 6 s: +3.89 m; vx=1.0 in 6 s: +4.875 m offline)
- [x] Fehlerpfade automatisiert (`tests/test_board_faults.py`, 2026-12-27): STOP in PLAYING, `/sim/push` ->
      Fall (`fall_down_state=2`) -> Board-Fault -> Damping -> IDLE, `SIGSTOP` -> `low_state stale 2096 ms` ->
      Fault -> IDLE -> Recovery (low_state_hz 92.0, fall 0) — ALL BOARD FAULT TESTS PASSED
- [x] GUI 8077 im Browser geklickt (LOAD -> ARM -> autom. PLAYING, Taste `w` -> vx 1.00, ZERO CMD -> cmd 0,
      DAMP -> IDLE) + Screenshot `docs/gui_8077_playing.png` (Headless-Chrome/CDP)
- [x] Demo-Lauf aufgenommen (`tools/demo_run.py`, 2026-12-27 18:45): Versuch 1 OK, 15.45 s, 304 Samples,
      `logs/demo_20261227_184529.jsonl` + `logs/demo_20261227_184529.json` (Details im README)
- [x] WSL-Clock-Jump-Workaround eingebaut (Clock-Guard + Retry in `demo_run.py`); `/low_state`-Publishing vom
      ROS-Timer in den Physik-Thread verlegt (Board bleibt bei Wall-Clock-Spruengen stabil)
**DoD:** Kompletter Zyklus laeuft ohne manuelle Tricks; Demo im Ticket. (ERFUELLT)

## M6 — Haertung & Tests (Status: DONE)
- [x] Unit-Tests Sim-Core (Modi, Mode-Uebergaenge, Fall-Erkennung, Stand, Policy-Kreisschluss) ohne ROS
- [x] ROS-Protokoll-Smoke-Test (`tests/test_bridge_ros.py`) — nach Physik-Thread-Publishing erneut gruen
- [x] Bestehende Board-Tests gruen: `python3 -m pytest utils/motion_board/tests -q` -> **54 passed in 0.62 s**
- [x] Latenz-/Rate-Check: Node publiziert `/low_state` mit 100 Hz (Physik-Thread, jeder 2. Step); beim Board
      ~82-92 Hz (3-s-Fenster, inkl. DDS/Scheduling), Loop 50 Hz (Mittel 49.4-49.8, Einbrueche durch Clock-Jumps),
      Demo-Sample-Abstand max 0.107 s, 22 Joints + IMU plausibel, `/fall_down`/`/odometer_state` vorhanden
- [x] Restliche Fehlerpfade automatisiert (`tests/test_board_faults.py`: STOP, Fall via `/sim/push`, Stale-LowState
      via `SIGSTOP`, Recovery)
- [x] README/Changelog aktualisiert; Spec §7/§8/§9 gepflegt + §10 Befunde (Clock-Jump, Board-Quirks)
**DoD:** Tests gruen, Spec §7 leer. (ERFUELLT)

## M7 — Optional: Weitere Sim-Features & Roboter-Paritaet (Status: BACKLOG)
- [x] `/odometer_state` (x, y, theta aus Freejoint) — bereits implementiert (10 Hz)
- [ ] `/remote_controller_state` (Buttons per Debug/Web injizieren)
- [ ] `GetUp` (2008) Semantik
- [ ] Gleicher Board-Node gegen echten K1 (nur Launch-Parameter anders)
- [ ] Parametrierbarer Sim↔Real-Umschalter
- [ ] Repo-Luecke melden: `booster_msgs/msg/RpcRespMsg.msg` fehlt in `core/src/ros2_ws` (lokal in `ros2_ws` ergaenzt)
- [ ] WSL-Clock-Jump dauerhaft beheben (Windows-Host-NTP mit Admin-Rechten oder `sudo timedatectl set-ntp false`)

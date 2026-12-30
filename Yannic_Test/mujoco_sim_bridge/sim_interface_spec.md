# Sim-Bridge Interface-Spec (Schritt 1) - Booster K1 in MuJoCo

Status: **implementiert & verifiziert (M1-M6, Stand 2026-12-27)** - Vertrag aus `board_node.py` +
`docs/k1_lowlevel_facts.md` + Beispiel-Output (Dennis, 2026-12-24) belegt; Abnahme mit unveraendertem
`board_node.py` in WSL (ROS 2 Humble). Offene optionale Punkte (M7): `/remote_controller_state`, `GetUp`.

## 1. Roboter

| Feld | Wert | Quelle |
|---|---|---|
| Modell | Booster K1 Education, **22 DOF** (kein "K12") | `k1_lowlevel_facts.md` §6 |
| Joint-Order | `JointIndexK1` 0-21 = `K1_JOINT_NAMES` in `backend/policy_config.py` | `k1_lowlevel_facts.md` §4 |
| Policy | `policies/Walk` (ONNX, 75 obs -> 22 act, 50 Hz) | `policies/Walk/policy.json` |

## 2. Topics (Board = Client, Bridge = Sim-Firmware)

| Topic | Typ | Board-Rolle | Bridge-Rolle | QoS (Board-Seite) | Rate |
|---|---|---|---|---|---|
| `/low_state` | `booster_interface/LowState` | sub | **pub** | RELIABLE, TRANSIENT_LOCAL, depth 1 | real ~300 Hz; Sim: Default **100 Hz** (jeder 2. Physik-Step, `--low-state-hz`), aus dem Physik-Thread |
| `/joint_ctrl` | `booster_interface/LowCmd` | pub | **sub** | RELIABLE, VOLATILE, depth 1 (`CMD_TYPE_SERIAL=1`) | 50 Hz + Prepare/ARM |
| `/fall_down` | `booster_interface/FallDownState` | sub | **pub** | RELIABLE, TRANSIENT_LOCAL, depth 1 | Event bzw. jeder Step |
| `/LocoApiTopicReq` | `booster_msgs/RpcReqMsg` | pub | **sub** | default depth 10 | pro RPC |
| `/LocoApiTopicResp` | `booster_msgs/RpcRespMsg` | sub | **pub** | default depth 10 | pro RPC (uuid echo!) |
| `/remote_controller_state` | `booster_interface/RemoteControllerState` | sub | optional pub | default depth 10 | event |
| `/odometer_state` | `booster_interface/Odometer` | (nicht genutzt) | optional pub | - | optional |

Fakten aus `board_node.py`:
- Board liest **`motor_state_serial`** (Laenge == 22 Pflicht sonst werden Joints/Temps ignoriert) fuer q, dq, temperature.
- Board sendet `/joint_ctrl` mit `cmd_type = CMD_TYPE_SERIAL (1)`, 22x `MotorCmd` (q, dq=0, tau, kp, kd, weight=0.0, mode=0); wirkt nur in Custom (Mode 3).
- `/low_state` hat **keinen Timestamp** -> Bridge muss durchgehend publizieren. Watchdog: stale wenn `now - last > low_state_timeout_s` (0.2 s, `policy.json` safety), ARM verlangt upright `|roll|,|pitch| <= 0.35 rad`.
- ARM-Sequenz: `GetStatus` -> `ChangeMode(1)` -> warten bis `current_mode==1 && current_body_control==2` -> `ChangeMode(3)` -> warten bis `current_mode==3` -> 1 s Interpolation -> das Board ruft selbst `machine.command("play")` auf (PLAYING; der GUI-Button `PLAY` ist nur im kurzen ARMED-Fenster aktiv). `GetStatus` wird alle 50 Ticks gepollt; verlaesst der Roboter Custom, disarmed das Board ohne Damping.
- Sim-only Services (`std_srvs/Trigger`, nicht Teil des Roboter-Protokolls): `/sim/reset` (Prepare-Pose aufrecht, `kDamping`, Stand wieder aktiv) und `/sim/push` (Stoerkraft auf den Trunk, fuer Fall-Erkennungstests; `--push-force` Default 100 N, `--push-duration` Default 0.25 s).

## 3. RPC-API

| api_id | Name | Request body | Response body | Sim-Verhalten |
|---|---|---|---|---|
| 2000 | ChangeMode | `{"mode": int}` | header `{"status":0}` | Mode-State-Machine (siehe §4) |
| 2017 | GetMode | `{}` | `{"mode": int}` | aktueller Mode |
| 2018 | GetStatus | `{}` | `{"current_mode": int, "current_body_control": int, "current_actions": []}` | aktueller Mode/Controller |
| 2022 | GetRobotInfo | `{}` | vendor | optional / nicht board-relevant |
| 2008 | GetUp | - | - | nicht noetig (offen) |

- `RpcReqMsg`/`RpcRespMsg`: `string uuid, header, body`. Resp muss die Request-`uuid` zurueckgeben; `header` = JSON-String mit `{"status": 0}` (0 = Erfolg).
- Modi: 0 kDamping, 1 kPrepare, 2 kWalking, 3 kCustom, 4 kSoccer.

## 4. Erwartetes Verhalten der Bridge pro Modus

| Mode | Verhalten in MuJoCo | GetStatus |
|---|---|---|
| 0 Damping | keine Motortorques (nur Modell-Dämpfung) | current_mode 0, body_control 1 |
| 1 Prepare | Prepare-Pose halten (Prepare-Gains aus `policy.json`), `/joint_ctrl` ignorieren | current_mode 1, **body_control 2** |
| 2 Walking | (Board nutzt es nicht; Safe-Exit) | current_mode 2 |
| 3 Custom | `/joint_ctrl`-PD anwenden: `tau = kp*(q_cmd-q) + kd*(dq_cmd-dq) + tau_ff`, geclamped | current_mode 3 |

- UK-Klarheit offen: `current_body_control` in Custom (Board prueft in Custom nur `current_mode==3`) und Pflicht `ChangeMode(3)` nur aus Prepare/Walking; Damping -> Custom wird vom echten Roboter **abgelehnt** (Board versucht es auch nicht, geht ueber Prepare). Sim muss dieselben Uebergaenge erlauben/ablehnen wie das Board erwartet.
- Upright-Check: `fall_down_state = 0 (IS_READY)` nur wenn Roboter aufrecht; sonst 1/2 ableiten (z.B. `|pitch|/|roll| > ~0.6 rad` oder Torso-Hoehe unter Schwelle -> HAS_FALLEN).
- `ChangeMode(kCustom)` sollte von der Bridge verweigert werden (`status != 0`), wenn Roboter nicht aufrecht ist (Vendor-Verhalten, facts §9).

## 5. Beobachtete `/low_state`-Form (Beispiel Dennis, 2026-12-24)

Quelle: `C:\Users\Yannic\Downloads\ros2_exaple_output_for_sim` (ros2 topic echo Output)

- `/fall_down`: `fall_down_state: 0`, `is_recovery_available: false` (mehrfach, konstant).
- `/low_state`:
  - `imu_state.rpy` ~ `[-0.0135, 0.4847, -0.0055]`, `gyro` ~ 1e-3, `acc` ~ `[-4.56, -0.12, 8.66]`
    -> Vorzeichenkonvention: acc/9.81 == projected gravity mit z **+1** aufrecht = `[-sin(pitch), sin(roll)cos(pitch), cos(roll)cos(pitch)]`. Bei rpy pitch 0.485 stimmt acc_x = -4.56. **Achtung: pitch 0.485 rad > 0.35 rad Upright-Gate -> in dieser Pose wuerde das Board ARM verweigern.**
  - `motor_state_parallel`: 22 Eintraege, `mode 0`, `ddq 0.0`, `reserve [0,0]`, `lost 0`, `temperature` 25-32 (realistische Werte), q/dq/tau_est befuellt.
  - `motor_state_serial`: 22 Eintraege, **gleiche q/dq wie parallel**, `temperature: 0`, sonst analog.
  - Board nutzt `motor_state_serial`: temp 0 ist faultfrei (warn >= 55, stop >= 70); fuer Optik lieber ~30 setzen.
- Die q-Werte des Beispiels sind **nicht** die Walk-Prepare-Pose (`policy.json prepare_state`, z.B. Hip Pitch -0.4 rad) -> Pose/Keyframe fuer den Sim-Start noch mit Dennis klaeren.
- Die Zeile `A message was lost!!! total count change:1` ist nur ein `ros2 topic echo`-Hinweis (QoS), kein Nachrichtenfeld.

Minimal-Schema fuer die Bridge (jedes `/low_state`):
```
imu_state: {rpy: [roll, pitch, yaw], gyro: [x, y, z], acc: [x, y, z]}
motor_state_parallel: 22x {mode:0, q, dq, ddq:0.0, tau_est, temperature:~30, lost:0, reserve:[0,0]}
motor_state_serial:   22x {mode:0, q, dq, ddq:0.0, tau_est, temperature:~30, lost:0, reserve:[0,0]}
```

## 6. Vorhandenes Modell (`model/`, abgelegt 2026-12-24)

- `model/K1_22dof.urdf` (28 KB, identisch mit `Desktop/Mujoco/K1_22dof.urdf` und `Downloads/K1_22dof (1).urdf`) + `model/meshes/` (52 STL, 20,6 MB; URDF referenziert 24 davon relativ als `meshes/<Name>.STL`, alle vorhanden).
- URDF: Root `world` -> `world_joint` (type `floating`) -> `trunk`, dann **22 revolute Gelenke in exakt `JointIndexK1`-Reihenfolge** (0 head_yaw ... 21 right_ankle_roll), 2 fixed Kamera-Joints, 23 Inertials.
- URDF-Gelenkgrenzen weichen leicht von `policy.json joint_limits_rad` ab (Bsp. head_pitch [-0.314, 0.794] vs [-0.31, 0.89]; knee [0, 2.321] vs [0, 2.35]) -> Policy-Werte sind die mjlab-Soft-Limits; URDF = Hardware-Limits.
- **URDF enthaelt KEINE Aktuatoren/Gains** (kein `<transmission>`, kein `<gazebo>`) und **MuJoCo laedt kein URDF direkt**.

### 6.1 MJCF selbst hergeleitet (2026-12-24)

Dennis hat keine XML -> `tools/urdf_to_mjcf.py` erzeugt `model/k1_mujoco.xml`:
- `<freejoint name="world_joint"/>` an `trunk` (URDF hat `world_joint` auskommentiert!), 22 Hinge-Joints (URDF-Reihenfolge == `JointIndexK1`), 23 Inertials (`fullinertia`), Visual-/Kollisions-Mesh-Geoms, 22 `<motor>` (ctrlrange = URDF `effort`), `timestep=0.005`, Boden/Licht.
- Annahmen aus Vendor-Referenz `poc/.../K1_22dof.xml`: joint damping 1.0, frictionloss 0.1, armature pro Gelenk.
- Validiert: `nq=29 nv=28 nu=22`, 19.67 kg, Walk-ONNX-Policy steht stabil (3 s, cmd=0, pitch 0.044, roll 0.004); reiner PD-Hold kippt (kein Balancer).
- Details: `README.md` im selben Ordner.

## 7. Laufzeitumgebung (entschieden 2026-12-24)

- **Zielsystem:** Linux Ubuntu 22.04; auf dem Entwicklungs-PC **WSL Ubuntu-22.04** (5 LTS, `DISPLAY=:0`/WSLg vorhanden).
- **ROS 2:** Humble (`/opt/ros/humble`, `rclpy` ok, `colcon` vorhanden).
- **MuJoCo:** 3.17.0 in WSL (Python 3.10.12, numpy 1.21.5) - `model/k1_mujoco.xml` laedt und `check_model.py` liefert identische Werte (0.5183 m). Windows-PC zum Entwickeln: MuJoCo 4.2.0 (Python 3.11).
- **Nachinstalliert (2026-12-27, WSL):** `onnxruntime` 1.23.2 (`pip install --user`, zieht numpy 2.2.6; MuJoCo 3.17.0 laeuft damit),
  Msg-Overlay-Workspace `Yannic_Test/mujoco_sim_bridge/ros2_ws` (`booster_msgs` + `booster_ros2_interface`) gebaut.
- **Achtung Repo-Luecke:** `core/src/ros2_ws/src/booster_msgs` hat kein `RpcRespMsg.msg`, `board_node.py` importiert es aber
  (`from booster_msgs.msg import RpcReqMsg, RpcRespMsg`). In `ros2_ws/src/booster_msgs/msg/RpcRespMsg.msg` lokal ergaenzt
  (`uuid, header, body` = wie Facts §6); `core/` selbst nicht geaendert.
- **Entschieden:** headless (kein Viewer); `/low_state` Default 100 Hz (`--low-state-hz`), Physik 200 Hz.
  *(Korrektur: 500 Hz war falsch; `timestep=0.005` = 200 Hz, Decimation 4 = 50 Hz Policy.)*
- **Publishing (2026-12-27):** `/low_state`, `/fall_down` (bei Aenderung) und `/odometer_state` (10 Hz) werden vom
  **Physik-Thread** publiziert (jeder `round(200/low_state_hz)`-te Step), nicht mehr von einem rclpy-Timer.
  Grund: rclpy-Timer nutzen `CLOCK_REALTIME`; bei WSL-Wall-Clock-Spruengen (~-1.95 s) stallen sie waehrend die
  Physik (Monotonic) weiterlaeuft. Details §10.

## 8. Umsetzungsstand / geklaerte Punkte (2026-12-27)

- [x] ~~MJCF-XML~~: selbst aus URDF hergeleitet (`model/k1_mujoco.xml`), Annahmen (damping/armature/collision) bei Bedarf tunen.
- [x] ~~Joint-Reihenfolge~~: URDF = `JointIndexK1` 0-21 (Identity-Mapping).
- [x] ~~Startpose der Bridge~~: Prepare-Pose aus `Walk/policy.json`, Root-Hoehe 0.5183 m, Mode startet in kDamping (0).
- [x] ~~`ChangeMode(1/3)` bei nicht-aufrechtem Roboter~~: wird mit `header.status=1` + `message` abgelehnt
      (Upright-Gate: `|roll|,|pitch| <= 0.5 rad`, `z >= 0.25 m`). `-> Damping` ist immer erlaubt.
- [x] `body_control`-Werte der Sim: Damping=1, Prepare=2 (Board prueft das), Walking=3, Custom=6 (Board prueft nur Mode).
- [x] `get_up` (2008): nicht implementiert, antwortet status 1; GetRobotInfo 2022 liefert Sim-Info mit status 0.
- [x] Fall-Erkennung mit unveraendertem Board verifiziert (`/sim/push` 100 N / 0.25 s -> `fall_down_state=2`
      -> Board-Fault `fall_down_state=2` -> Damping -> IDLE).
- [x] Stale-LowState-Pfad verifiziert (`SIGSTOP` auf Bridge -> Board-Fault `low_state stale 2096 ms (> 200 ms)`
      -> IDLE -> nach `SIGCONT` Recovery `low_state_hz=92.0`, `fall_down_state=0`).
- [x] STOP in PLAYING verifiziert (Board bleibt PLAYING, `cmd` 0, Warning `commands zeroed — policy keeps
      balancing in place`).
- [x] Demo/GUI-Abnahme: `tools/demo_run.py` (Versuch 1 OK), GUI-Klicks + Screenshot `docs/gui_8077_playing.png`.

## 9. Implementierung (M4, 2026-12-27)

- `sim_core.py` (`K1Sim`): reine MuJoCo-Logik, kein ROS.
  - `change_mode(mode)` mit Mode-State-Machine; `apply_low_cmd(q,dq,tau,kp,kd)`; `step()` (ein Physik-Step 5 ms);
    `snapshot()` -> `SimSnapshot` (rpy/gyro/acc, q/dq/tau_est, root_pos, mode, body_control, fall_down_state, stand_active).
  - **Virtual Stand:** `model/k1_mujoco.xml` hat `<weld name="stand_weld" body1="trunk" body2="world" active="false"/>`
    (Trunk auf `qpos0` = 0,0,0.5183 aufrecht). `stand=True` aktiviert ihn in Damping/Prepare/Walking/Custom.
    In Damping haelt der Stand die Prepare-Pose (sonst sackenArme/Kopf, das Board captured eine krumme Prime-Pose).
    In Custom loest er nach `stand_hold_s = prepare_state.interpolation_s + 0.05` (= 1.05 s) – also wenn das Board
    die 1-s-Interpolation beendet hat und in PLAYING die Policy einblendet. `stand=False` (`--no-stand`): Roboter faellt
    in Damping/Prepare (Fall-Erkennungstests).
  - **Custom PD:** `tau = kp*(q_cmd - q) + kd*(dq_cmd - dq) + tau_ff`, geclamped auf URDF-`effort`; nur `CMD_TYPE_SERIAL`.
    LowCmd wird auch in Prepare gespeichert (Board primed dort), wirkt aber erst in Custom (bzw. Walking).
  - **Fall-Erkennung:** `fall_down_state = 0` wenn `|roll|,|pitch| <= 0.6 rad` und `z >= 0.25 m`, sonst 2 (HAS_FALLEN).
- `sim_board_node.py` (`SimBoardNode`): rclpy-Node, 200-Hz-Physik-Thread mit Echtzeit-Pacing; publiziert
  `/low_state` (100 Hz Default = jeder 2. Step), `/fall_down` (bei Aenderung) und `/odometer_state` (10 Hz) direkt
  aus dem Physik-Thread; QoS wie Board; RPC-Callback (uuid echo, header JSON); Services `/sim/reset` und
  `/sim/push` (Trigger); CLI `--stand/--no-stand`, `--low-state-hz`, `--push-force`, `--push-duration`.
  Log alle 2 s inkl. `dt`, `steps`, `max_gap` (Monotonic-Abstand der Physik-Steps), `low_pub`, `cmd`, `rej`.
- **Getestet (WSL, 2026-12-27):**
  - `tests/test_sim_core.py --policy --seconds 4` und `--seconds 6 --vx 1.0` (+4.875 m, stabil):
    Modi, ChangeMode-Regeln, Stand, Fall ohne Stand, Policy-Kreisschluss.
  - `tests/test_bridge_ros.py`: Topics/RPC/Reset, **ALL ROS BRIDGE TESTS PASSED** (nach Physik-Thread-Umstellung).
  - `tests/test_board_faults.py`: STOP / Push-Fall / Stale-LowState / Recovery, **ALL BOARD FAULT TESTS PASSED**.
  - `pytest utils/motion_board/tests -q`: **54 passed in 0.62 s**.
  - `tools/demo_run.py`: **DEMO OK** (Versuch 1, 15.45 s, 304 Samples; `logs/demo_20261227_184529.*`).
  - GUI 8077 per Klicks: LOAD -> ARM -> PLAYING -> `w` (vx 1.00) -> ZERO CMD -> DAMP -> IDLE;
    Screenshot `docs/gui_8077_playing.png`.
  Details im `README.md`.

## 10. Befunde & Betrieb (2026-12-27)

- **WSL2-Clock-Jump:** Windows-Host nicht NTP-synchron (`w32tm`: Local CMOS Clock, nicht synchronisiert, ~2 s
  voraus); `systemd-timesyncd` in WSL (Poll 32 s, Offset ~-1.974 s) steppt die WSL-Uhr etwa alle ~32 s um
  ~-1.95 s zurueck. `CLOCK_REALTIME`-basierte rclpy-Timer stallen dabei ~2 s (Board-Control-Tick pausiert;
  vor der Publishing-Umstellung auch der Bridge-LowState-Timer -> Board-Fault `low_state stale ~2000 ms`).
  Mit Physik-Thread-Publishing blieb das Board in Testlaeufen PLAYING (diag 22 s mit Jump bei t=5.75 s,
  danach Loop 49.7 Hz); in der Walking-Phase kann ein Jump den Roboter dennoch aus dem Gleichgewicht bringen.
  Workaround: `tools/demo_run.py` (Clock-Guard + Retry, Fenster zwischen Jumps nutzen). Dauerhaft: Windows-Host
  NTP-synchronisieren (Admin: `w32tm /config ... /resync`) oder in WSL `sudo timedatectl set-ntp false`.
- **Board-Quirks (unveraendert, dokumentiert):** `DAMP` aus aktivem Zustand laeuft ueber `state=FAULT`,
  `fault_reason="damp"` -> `ChangeMode(0)` -> IDLE (`fault_reason` bleibt `"damp"`); `DAMP` aus IDLE setzt
  `fault_reason="ok"`. `arm` verlangt geladene Policy, `--stand-secured`, aufrecht (0.35 rad) und
  `fall_down_state=0`.
- **Stand-Weld:** Freigabe nach 1.05 s Custom-Interpolation ist persistent bis `/sim/reset`; nach `DAMP` aus
  PLAYING faellt der Roboter daher ohne Stand.
- **Repo-Luecke:** `booster_msgs/msg/RpcRespMsg.msg` fehlt in `core/src/ros2_ws`; lokale Kopie in
  `Yannic_Test/mujoco_sim_bridge/ros2_ws/src/booster_msgs/msg/` (Package `booster_msgs` + `booster_ros2_interface`
  -> `booster_interface`). `core/`/`utils/`/`poc/` bleiben unveraendert.

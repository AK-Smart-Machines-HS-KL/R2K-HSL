# K1 MuJoCo Sim-Bridge (`Yannic_Test/mujoco_sim_bridge`)

Arbeitsordner fuer die Bruecke: `board_node.py` (Board, unveraendert im Repo) <-> MuJoCo-Sim-Firmware.
Alles hier ist neu; im Projekt (`core/`, `utils/`, `poc/`) wird nichts geaendert.

## Inhalt

```
Yannic_Test/mujoco_sim_bridge/
├── sim_interface_spec.md          Interface-Vertrag (Topics, RPC, Modi, low_state-Format)
├── sim_core.py                    reine MuJoCo-Sim (Modi, PD, Stand, Sensor-Snapshot; kein ROS)
├── sim_board_node.py              ROS-2-Node (rclpy): Topics + RPC + Physik-Thread (200 Hz)
├── model/
│   ├── K1_22dof.urdf              Original-URDF (von Dennis)
│   ├── meshes/                    52 STL, URDF referenziert 24 davon
│   └── k1_mujoco.xml              aus der URDF erzeugte MJCF (unser MuJoCo-Modell)
├── tools/
│   ├── urdf_to_mjcf.py            URDF -> MJCF (+ 22 Motoren, stand_weld)
│   ├── check_model.py             Modell-Check: Laden, Masse, Root-Hoehe, optional PD-Hold-Test
│   ├── test_policy_stand.py       Walk-ONNX-Policy im geschlossenen Kreis (50 Hz)
│   └── demo_run.py                Demo-Lauf ueber Board-API: Stand -> Teleop w -> DAMP (JSONL+Summary)
├── tests/
│   ├── test_sim_core.py           Offline-Tests (Modi, Fall, Policy-Kreisschluss, kein ROS)
│   ├── test_bridge_ros.py         ROS-Protokoll-Smoke-Test gegen laufenden sim_board_node
│   └── test_board_faults.py       Fehlerpfad-Integrationstest gegen echtes Board + Bridge
├── docs/
│   └── gui_8077_playing.png       Screenshot der Board-GUI 8077 im Zustand PLAYING (vx=1.00)
├── ros2_ws/                       eigener Msg-Overlay-Workspace (siehe "WSL-Setup")
├── logs/                          Board-Traces, Demo-Laeufe (demo_<ts>.jsonl / .json)
├── README.md
├── TRELLO_MILESTONES.md
└── sim_interface_spec.md
```

## Modell aus der URDF hergeleitet (2026-12-24)

Dennis hat keine MJCF-XML -> `tools/urdf_to_mjcf.py` erzeugt `model/k1_mujoco.xml`:

- **Kinematik/Inertials 1:1 aus der URDF.** 23 Inertials, Masse gesamt 19.67 kg.
  URDF-Inertials mit rpy != 0 werden in den Body-Frame rotiert (`fullinertia`; MuJoCo erlaubt kein `quat` + `fullinertia`).
- **Root:** Die URDF hat den `world_joint` (floating) auskommentiert (Root-Link ist `trunk`).
  Der Konverter haengt `<freejoint name="world_joint"/>` an `trunk` und setzt die Root-Hoehe aus `--root-height`.
  nq=29, nv=28, nu=22. `qpos0[2] = 0.5183 m` (Prepare-Pose, Fuesse auf z=0).
- **Grenzen:** URDF `limit lower/upper` (Hardware) als `range`; `effort` als Motoren-`ctrlrange` (Torque-Clamp).
- **Geoms:** URDF-`visual` -> Mesh-Geoms ohne Kollision (Gruppe 2); URDF-`collision` -> Kollisions-Mesh-Geoms (Gruppe 3, hidden).
- **Option:** `timestep=0.005` = **200 Hz Physik**, 4 Decimation -> **50 Hz Policy** (`Walk/policy.json rate_hz`).
- **Aktuatoren:** 22 `<motor name="m_<joint>" gear="1"/>` in URDF-Reihenfolge == `JointIndexK1` (0..21).
  kp/kd kommen NICHT aus dem XML, sondern aus `policy.json` (PD im Bridge-Code).
- **Virtual Test Stand:** `<equality><weld name="stand_weld" body1="trunk" body2="world" active="false"/>`.
  Standardmaessig aus; `sim_core.py` aktiviert sie ueber `data.eq_active[0]`, solange der Roboter im Stand haengt.
- **ANNAHMEN (nicht in der URDF, aus Vendor-Referenz `poc/mujoco_legswing/booster-k1/assets/K1_22dof.xml`):**
  `joint damping=1.0`, `frictionloss=0.1`, `armature` punktuell (head 0.002, shoulder/elbow 0.001,
  hip_pitch 0.0478125, hip_roll 0.0339552, hip_yaw 0.0282528, knee 0.095625, ankle 0.0565).
  Falls die Simulation dadurch anders laeuft als der echte Roboter: hier als erstes justieren.
- **Kollisionen:** URDF-Kollisionsmeshes sind die STL-Dateien; MuJoCo bildet daraus Convex Hulls.
  Ladezeit 0.14 s. Spaeter ggf. auf `*_Collision.STL` umstellen.

## Sim-Firmware (`sim_core.py` + `sim_board_node.py`)

`sim_core.py` (kein ROS) bildet die Firmware-Logik ab:

| Mode | Torque | GetStatus (`current_body_control`) |
|---|---|---|
| 0 kDamping | Stand aktiv: Prepare-Pose halten (Halt im Staender); ohne Stand: 0 Nm (faellt) | 1 |
| 1 kPrepare | Prepare-Pose mit `prepare_state.kp/kd` | 2 |
| 2 kWalking | letztes `/joint_ctrl`-Ziel halten (Board-Safe-Exit) | 3 |
| 3 kCustom | `/joint_ctrl`-PD: `tau = kp*(q_cmd-q) + kd*(dq_cmd-dq) + tau_ff`, geclamped | 6 (nicht board-relevant) |
| 4 kSoccer | Stub = wie kPrepare | 6 |

- **ChangeMode-Regeln:** `Damping -> Custom` wird abgelehnt (status != 0); `Prepare`/`Custom` nur aus aufrechter Pose
  (`|roll|,|pitch| <= 0.5 rad`, z >= 0.25 m). `-> Damping` immer erlaubt (auch aus Fall-Lage).
- **Virtual Stand:** Zwischen Prepare und Custom-Interpolation wuerde reine Gelenk-PD den Biped in ~1 s
  nach vorne kippen. Die Sim haelt deshalb den Trunk per Weld aufrecht, solange sie im Stand haengt
  (entspricht `--stand-secured` am Board). Im Custom-Modus wird der Stand nach
  `prepare_state.interpolation_s + 0.05 s` (1.05 s) geloest – genau wenn das Board in PLAYING geht und
  die Policy einblendet. Danach ist der Roboter frei (Policy steht / laeuft; Damping laesst ihn fallen).
  `--no-stand` deaktiviert den Stand komplett (fuer Fall-Erkennungstests).
- **Sensor-Snapshot fuer `/low_state`:** rpy aus Root-Quaternion, gyro = `qvel[3:6]` (Body-Frame),
  acc = `[0,0,9.81]` in Body-Frame (aufrecht `[0,0,+9.81]`, wie Dennis' Beispiel), q/dq aus den 22 Hinges,
  `tau_est` = zuletzt kommandiertes Drehmoment, `temperature` = 30 C. `motor_state_serial` == `motor_state_parallel`.
- **`fall_down_state`:** 0 (`IS_READY`) wenn `|roll|,|pitch| <= 0.6 rad` und `z >= 0.25 m`, sonst 2 (`HAS_FALLEN`).
  `/fall_down` wird nur bei Aenderung publiziert (TRANSIENT_LOCAL).
- **RPC:** ChangeMode 2000, GetMode 2017, GetStatus 2018, GetRobotInfo 2022; GetUp 2008 -> status 1 (nicht implementiert).
  Response uuid = Request uuid, `header` = `{"status": 0|1, "message": ...}`, `body` JSON.

`sim_board_node.py` (rclpy):

- **Physik-Thread 200 Hz** (Echtzeit-Pacing, `mj_step` mit `timestep=0.005`). `/low_state` wird **aus dem Physik-Thread** jede
  `_pub_every = round(200 / --low-state-hz)` Schritte publiziert (Default 100 Hz = jeder 2. Step), nicht per ROS-Timer:
  rclpy-Timer laufen auf Wall-Clock und stallen bei Wall-Clock-Spruengen (WSL2, siehe "Befunde"), waehrend die Physik
  (Monotonic) weiterlaeuft. `/fall_down` nur bei Aenderung, `/odometer_state` alle `round(hz/10)` Publikationen (10 Hz).
  Alle Simulations-Zugriffe sind ueber einen Lock geschuetzt.
- pub `/low_state`, `/fall_down` (RELIABLE, TRANSIENT_LOCAL, depth 1), `/LocoApiTopicResp`, `/odometer_state` (10 Hz).
- sub `/joint_ctrl` (RELIABLE, VOLATILE, depth 1; nur `CMD_TYPE_SERIAL`), `/LocoApiTopicReq`.
- Services (`std_srvs/Trigger`):
  - `/sim/reset` — Prepare-Pose aufrecht, `mode=kDamping`, Stand-Weld wieder aktiv (`stand_released` zurueckgesetzt).
  - `/sim/push` — **nur Sim**: kurzer Stoerkraft-Impuls auf den Trunk (Fall-Erkennungstest). Kraft/Dauer aus
    `--push-force` (Default `100.0` N) und `--push-duration` (Default `0.25` s); 60/100/150/200 N kippen die Policy,
    100 N -> Fall (`fall_down_state=2`) nach ~0.48 s.
- CLI: `--model`, `--policy-json`, `--stand / --no-stand`, `--low-state-hz`, `--push-force`, `--push-duration`.
- Log (alle 2 s): `t=.. mode=.. bc=.. fall=.. rpy=(..) z=.. stand=on|off low_pub=.. cmd=.. rej=.. dt=..s steps=..
  max_gap=..ms` (Physik-Thread: Wall-Clock-`dt`, Schritte und groesster Monotonic-Abstand zwischen Steps im Fenster).
- **Stand-Verhalten:** Sobald der Stand im Custom-Interp nach 1.05 s freigegeben ist, bleibt er bis zum naechsten
  `/sim/reset` geloest. `DAMP` aus PLAYING laesst den Roboter daher ohne Stand fallen (`fall_down_state=2`);
  `tools/demo_run.py` und `tests/test_board_faults.py` rufen vor jedem Versuch `/sim/reset` auf.

## Validierung (2026-12-27)

```
# lokal (Windows, Python 3.11, MuJoCo 4.2.0, onnxruntime 1.23.2)
python tools/urdf_to_mjcf.py --root-height 0.5183
python tools/check_model.py
python tests/test_sim_core.py --policy --seconds 4
python tests/test_sim_core.py --policy --seconds 6 --vx 0.8

# in WSL Ubuntu 22.04 (ROS 2 Humble, MuJoCo 3.17.0, numpy 2.2.6, onnxruntime 1.23.2)
source /opt/ros/humble/setup.bash
source ros2_ws/install/setup.bash
python3 tests/test_sim_core.py --policy --seconds 4
python3 tests/test_sim_core.py --policy --seconds 6 --vx 1.0
python3 sim_board_node.py --stand &
python3 tests/test_bridge_ros.py

# Board-Tests (unveraendertes Board, kein ROS noetig)
python3 -m pytest utils/motion_board/tests -q

# Integrations-/Fehlerpfad-Test (Bridge + Board laufen, ROS_DOMAIN_ID passend setzen)
python3 sim_board_node.py --stand --low-state-hz 100 &
python3 utils/motion_board/backend/board_node.py --policies-dir utils/motion_board/policies \
  --log-dir Yannic_Test/mujoco_sim_bridge/logs --stand-secured --host 0.0.0.0 --port 8077 &
python3 tests/test_board_faults.py

# Demo-Lauf (schreibt logs/demo_<ts>.jsonl + .json)
python3 tools/demo_run.py
```

Ergebnisse:

- `tests/test_sim_core.py` (WSL, 2026-12-27): Modi/ChangeMode-Regeln, Stand, Fall ohne Stand (`pitch=+0.81`,
  `fall_down_state=2`), Policy-Kreisschluss mit Board-Sequenz (Prepare -> Custom 1 s Interpolation -> Policy):
  Stand geloest 0.06 s nach PLAYING-Start, rpy (+0.004, +0.045), z 0.549 m (4 s stabil).
  `--seconds 6 --vx 1.0`: +4.875 m vorwaerts (root=(+4.875, -0.041, 0.524)), stabil.
- `tests/test_bridge_ros.py`: `/low_state` ~92 Hz beim Client (Node 100 Hz), 22 Motoren parallel/serial,
  IMU plausibel, `/fall_down=0`, `/odometer_state` da; GetStatus/GetMode; Damping->Custom abgelehnt;
  Prepare (`body_control=2`); Custom + 1 s Interpolation aufrecht; Damping; unbekannte API -> status 1; `/sim/reset`.
  Nach Umstellung auf Physik-Thread-Publishing erneut: **ALL ROS BRIDGE TESTS PASSED**.
- `pytest utils/motion_board/tests -q` (WSL): **54 passed in 0.62 s** (Board-Code unveraendert).
- `tests/test_board_faults.py` (WSL, gegen echtes Board + Bridge, nach Physik-Thread-Publishing):
  **ALL BOARD FAULT TESTS PASSED** —
  1. STOP in PLAYING: bleibt PLAYING, `cmd` = 0, `fall_down_state=0`, warnings
     `['commands zeroed — policy keeps balancing in place']`;
  2. `/sim/push` (100 N, 0.25 s) -> `fall_down_state=2` -> Board-Fault `fault_reason='fall_down_state=2'`
     -> Damping -> IDLE;
  3. `SIGSTOP` auf `sim_board_node.py` -> Watchdog-Fault `fault_reason='low_state stale 2096 ms (> 200 ms)'`
     -> IDLE; danach `SIGCONT`: Recovery `low_state_hz=92.0`, `fall_down_state=0`, IDLE.
- **Demo-Lauf (M5, `tools/demo_run.py`, WSL, 2026-12-27 18:45):** Versuch 1 OK in 15.45 s:
  `LOAD Walk` -> `/sim/reset` -> `ARM` -> PLAYING nach 1.13 s -> 10.03 s Stand -> Teleop `w` 3.0 s
  -> 0.56 s Settle -> `stop` + `damp` -> IDLE nach 0.19 s. 304 Telemetrie-Samples bei 20 Hz, groesster
  Sample-Abstand 0.107 s, keine Clock-Jumps im Fenster. Stand: max|roll| 0.008 / max|pitch| 0.047 rad,
  `low_state_hz` 83.4-91.7 (Mittel 87.3), Loop Mittel 49.4 Hz. Walk: max|roll| 0.013 / max|pitch| 0.071 rad,
  `cmd.vx` bis 1.0, `low_state_hz` 85.6-92.4 (Mittel 88.6), Loop Mittel 49.8 Hz. Keine Faults; im
  DAMP-Phasenwechsel erscheint erwartungsgemaess kurz `state=FAULT`, `fault_reason='damp'` vor IDLE
  (Board-State-Machine). Dateien: `logs/demo_20261227_184529.jsonl`, `logs/demo_20261227_184529.json`,
  Board-Trace `logs/policy_trace_Walk_20261227_184529.jsonl`.
- **GUI-Klicktest (M5, 2026-12-27):** Board-GUI `http://localhost:8077` im Browser (Windows-Host gegen WSL-Board)
  per echten Klicks bedient: `LOAD` (Policy Walk: `obs=75 22j 50Hz`) -> `ARM` -> Board geht nach der
  1-s-Interpolation automatisch auf PLAYING (`board_node.py` ruft `machine.command("play")` selbst auf; der
  `PLAY`-Button ist nur im kurzen ARMED-Fenster aktiv) -> Taste `w` gehalten: `cmd.vx=1.00` -> `ZERO CMD`:
  `cmd=0` -> `DAMP`: IDLE. Screenshot: `docs/gui_8077_playing.png` (1400x1082, PLAYING, 22 Joints,
  `low_state 92 Hz`, `loop 50 Hz`, `fall 0`, `vx 1.00`), erstellt mit Headless-Chrome per CDP
  (`Page.captureScreenshot`), da das OpenCode-Browserfenster nicht sichtbar ist.
- **Board-Smoke-Test (M5, 2026-12-27):** echter `utils/motion_board/backend/board_node.py` unveraendert
  gegen die Bridge (WSL, `--stand-secured`, Port 8077): `LOAD Walk -> ARM -> PLAYING` erreicht,
  nach 2 s PLAYING roll +0.003, pitch +0.042 rad, `fall_down_state=0`, Loop 50 Hz; Teleop `w` 1 s ok;
  `DAMP` -> IDLE (ohne Stand faellt der Roboter danach erwartungsgemaess; `/sim/reset` richtet ihn wieder auf).

## WSL-Setup (erledigt 2026-12-27)

- **onnxruntime** in WSL nachinstalliert (`python3 -m pip install --user onnxruntime` -> 1.23.2, zieht numpy 2.2.6).
- **Msg-Workspace:** Im Repo fehlt `booster_msgs/msg/RpcRespMsg.msg` (Board importiert
  `booster_msgs.msg.RpcRespMsg`), deshalb liegt unter `ros2_ws/src/` eine Kopie von `booster_msgs`
  (mit ergaenztem `RpcRespMsg.msg`) und `booster_ros2_interface` (Package-Name `booster_interface`).
  Build (in WSL):
  ```
  source /opt/ros/humble/setup.bash
  cd Yannic_Test/mujoco_sim_bridge/ros2_ws
  colcon build --packages-select booster_msgs booster_interface
  ```
  Achtung: Das ist ein lokaler Workaround; auf dem echten K1 kommt `RpcRespMsg` aus
  `/opt/booster/BoosterRos2`. Das Repo unter `core/src/ros2_ws` wurde nicht angefasst.

## Board starten (WSL, Kurzanleitung)

```
source /opt/ros/humble/setup.bash
source /mnt/c/Users/Yannic/Desktop/R2K-HSL/Yannic_Test/mujoco_sim_bridge/ros2_ws/install/setup.bash
cd /mnt/c/Users/Yannic/Desktop/R2K-HSL/Yannic_Test/mujoco_sim_bridge
python3 sim_board_node.py --stand --low-state-hz 100 &

cd /mnt/c/Users/Yannic/Desktop/R2K-HSL
python3 utils/motion_board/backend/board_node.py \
  --policies-dir utils/motion_board/policies \
  --log-dir Yannic_Test/mujoco_sim_bridge/logs \
  --stand-secured --host 0.0.0.0 --port 8077
# Browser: http://localhost:8077  -> LOAD Walk -> ARM (PLAYING kommt nach der 1-s-Interpolation automatisch)

# Demo-Lauf ueber die Board-API (10 s Stand + 3 s Teleop w + DAMP, mit /sim/reset und Clock-Jump-Guard):
cd /mnt/c/Users/Yannic/Desktop/R2K-HSL/Yannic_Test/mujoco_sim_bridge
python3 tools/demo_run.py            # Optionen: --stand-seconds, --walk-seconds, --max-attempts, --log-dir, --base
```

Fuer `tools/demo_run.py` muss das Msg-Overlay sourced sein (es ruft `/sim/reset` per rclpy auf); mit
`--no-reset` laeuft es ohne ROS-Reset, startet dann aber nur aus aufrechter Damping-Pose. Der Clock-Jump-Guard
protokolliert jeden Rueckwaertssprung von `time.time()` (> 0.25 s) in der Summary und wiederholt einen
fehlgeschlagenen Versuch automatisch (bis `--max-attempts`, Default 4).

## Befunde & Workarounds (2026-12-27)

- **WSL2-Clock-Jump (Blocker fuer lange Laeufe):** Der Windows-Host ist nicht NTP-synchron (`w32tm /query /status`:
  `Quelle: Local CMOS Clock`, `Sprungindikator: 3 (nicht synchronisiert)`); die Windows-Uhr laeuft ~2 s vor.
  `systemd-timesyncd` in WSL (Poll 32 s, Offset ~`-1.974 s`) steppt die WSL-Uhr deshalb etwa alle 32 s um
  ~`-1.95 s` zurueck (gemessen mit `clockwatch.py`: `realtime_gap=-1.944..-1.954 s` bei t=12.21, 44.46, 76.72...).
  - **Wirkung:** rclpy-Timer laufen auf `CLOCK_REALTIME` -> der 50-Hz-Control-Tick des Boards setzt bei jedem
    Ruecksprung ~2 s aus; vor der Umstellung auch der `/low_state`-Publish-Timer der Bridge -> Board-Watchdog
    sah `low_state stale ~2000 ms` -> FAULT. Seit `/low_state` aus dem **Physik-Thread** (Monotonic) publiziert
    wird, bleibt der Sensorstrom lueckenlos; das Board ueberlebt die Jumps meist (diag 22 s mit Jump bei t=5.75 s:
    PLAYING bis Ende, `loop_hz` danach 49.7; der Control-Tick pausiert ~2 s, Bridge haelt in Custom das letzte
    LowCmd-PD-Ziel). In der Walking-Phase kann ein Jump den Roboter trotzdem aus dem Gleichgewicht bringen.
  - **Workaround:** `tools/demo_run.py` = Clock-Guard + Retry; Fenster zwischen zwei Jumps (~32 s) nutzen.
    Fuer manuelle Laeufe: direkt nach einem Jump starten.
  - **Dauerhafte Fixes (brauchen Admin/Passwort, hier nicht moeglich):** Windows-Uhr synchronisieren
    (erhoehte Konsole: `w32tm /config /manualpeerlist:"time.windows.com" /syncfromflags:manual /update` +
    `w32tm /resync` bzw. Windows-Einstellung "Uhrzeit automatisch"), oder in WSL `sudo timedatectl set-ntp false`.
- **Board-Quirks (nicht unser Code, `board_node.py` bleibt unveraendert):**
  - `DAMP` aus PLAYING/ARMED/PREPARING fuehrt intern ueber `state=FAULT` mit `fault_reason="damp"` -> RPC
    `ChangeMode(0)` -> IDLE; `fault_reason` bleibt danach `"damp"` stehen (kein Fehler).
  - `DAMP` aus IDLE setzt `fault_reason="ok"` und loggt `event=damping ok` (bleibt bis zum naechsten Fault stehen).
  - `arm` wird abgelehnt (`warnings=["arm refused: ..."]`), wenn Policy nicht geladen, `fall_down_state != 0`,
    nicht aufrecht (> 0.35 rad) oder `--stand-secured` fehlt.
- **Repo-Luecke `RpcRespMsg.msg`:** siehe "WSL-Setup" — lokal in `ros2_ws/src/booster_msgs/msg/` ergaenzt;
  `core/`/`utils/`/`poc/` wurden nicht geaendert. Bei Gelegenheit an Dennis melden.

## Umgebung

Lokal (Windows, Python 3.11.9): `pip install mujoco` -> mujoco 4.2.0; numpy 1.26.4, onnxruntime 1.23.2.
WSL (Ubuntu 22.04.5, Python 3.10.12): ROS 2 Humble, MuJoCo 3.17.0, numpy 2.2.6, onnxruntime 1.23.2.

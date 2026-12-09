# K1 Low-Level Interface — Probed Facts (Motion Board GATE 0)

> **Probed live:** 2026-12-02, SSH from dev laptop (`~/.ssh/config` alias `k1`).
> **Method:** read-only ROS 2 probes per project folklore discipline (k1_kick_head_vendor_audit.md §5).
> **Status:** read-only probes complete. ChangeMode motion probes (0→1→0 on stand) still gated on stand confirmation.

## 1. Access & environment

| Fact | Value | Note |
|---|---|---|
| Robot address | `192.168.50.23` (maker4 network) | KB's `10.42.0.102` is OUTDATED |
| Hostname / user | `Kevin` / `booster` | KB spelling "Kev1n" refers to the topic namespace, hostname is "Kevin" |
| SSH alias | `k1` (key auth, BatchMode-clean) | `~/.ssh/config` on dev laptop |
| OS | Ubuntu 22.04.5 LTS | minimized image |
| Kernel / arch | `5.15.148-rt-tegra aarch64` | Jetson, REALTIME kernel — good for the control loop |
| Compute | 4 cores, 7.4 GB RAM, 391 GB free NVMe | |
| ROS | Humble, `/opt/ros/humble` | robot-native env via `source /opt/booster/BoosterRos2Interface/install/setup.bash` |
| Python | 3.10.12, pip 25.1.1 | |
| Firmware/CLI | **`booster-cli v1.8.1.2`** | KB recorded v1.7.2.0 — robot is NEWER; every vendor gate (incl. ≥ v1.8.0.9) GREEN |
| Internet | pypi.org reachable from robot | wheel install possible if ever needed |
| ML stack (ALREADY installed) | **torch 2.7.0, onnxruntime-gpu 1.22.0, onnx 1.18.0, numpy 1.26.3, scipy 1.15.3** | JIT AND ONNX policies run out of the box — no deploy step for deps |
| Vendor Python SDK | `booster_robotics_sdk_python 1.6.3` at `/opt/booster/python3/site-packages` (+ `boosteros 1.2.0`) | not on default PYTHONPATH; reference only — we build our own rclpy loop |
| Vendor C++ headers on robot | `/opt/booster/python3/site-packages/include/booster/robot/b1/b1_api_const.hpp` | source of JointIndexK1 below |
| Fleet relays | `/internal_fleet_relay`, `/external_fleet_relay_Kev1n` run ON the robot | our relay chain is robot-resident |

## 2. Low-level topics (live-verified)

| Topic | Type | Rate | Direction | Notes |
|---|---|---|---|---|
| `/low_state` | `booster_interface/msg/LowState` | **~300–470 Hz** (board telemetry window dependent; steady-state confirmed live) | robot → us | 1 publisher, RELIABLE/TRANSIENT_LOCAL; **NO timestamp field** — staleness watchdog must be rate-based (msg-count per window), not timestamp-based; TRANSIENT_LOCAL delivers one stale sample on join — ignore first sample on subscribe; DDS discovery takes ~5 s before data flows |
| `/joint_ctrl` | `booster_interface/msg/LowCmd` | n/a (0 publishers) | us → robot | **exactly 1 subscriber (firmware)**, BEST_EFFORT/VOLATILE → our publisher uses BEST_EFFORT/VOLATILE; commands take effect ONLY in Custom mode (`ChangeMode` first) |
| `/fall_down` | `booster_interface/msg/FallDownState` | event | robot → us | `fall_down_state`: IS_READY=0 / IS_FALLING=1 / HAS_FALLEN=2 / IS_GETTING_UP=3 |
| `/LocoApiTopicReq` | **`booster_msgs/msg/RpcReqMsg`** | RPC | us → robot | our relay's message type IS the robot-native type — zero new msg plumbing. ChangeMode = header `{"api_id": 2000}`, body `{"mode": int}` |
| `/remote_controller_state` | `booster_interface/msg/RemoteControllerState` | event | robot → us | no data during probe (no remote connected) — verify at bring-up |
| `/motion_state` | `booster/msg/MotionState` | — | robot → us | **type not in the sourced interface package, no data received** — use RPC `GetMode` (2017) / `GetStatus` (2018) for mode queries instead |
| `/odometer_state` | `booster_interface/msg/Odometer` | ~170–320 Hz | robot → us | reconfirms the 2026-09-06 correction (~490 Hz claim was relay-side; direct echo shows ~300 Hz here) |
| `/imu/data` | sensor_msgs/Imu | not probed | robot → us | redundant to LowState.imu_state for our purposes |

Adjacent but not used by the board: `/joint_states`, `/odom`, `/kick_ball`, `/robocup_behavior_status`, `/trained_traj_status`, `/robot_states`, `/enter_safe_mode`, head/camera/vision topics.

## 3. Message definitions (robot-authoritative, identical to local `booster_ros2_interface` snapshot)

```
LowState:  ImuState imu_state
             float32[3] rpy        # 0 roll, 1 pitch, 2 yaw
             float32[3] gyro       # rad/s
             float32[3] acc        # m/s^2
           MotorState[] motor_state_parallel   # K1: 22 entries (live-verified)
           MotorState[] motor_state_serial     # 22 entries (zeros/mirror on K1)
MotorState: int8 mode, float32 q, dq, ddq, tau_est, int8 temperature (-100..150),
            uint32 lost, uint32[2] reserve  # reserve[0]=error flags, reserve[1]=comm freq 0-800
LowCmd:     int8 cmd_type   # CMD_TYPE_PARALLEL=0 (K1 legs), CMD_TYPE_SERIAL=1
            MotorCmd[] motor_cmd
MotorCmd:   int8 mode, float32 q, dq, tau, kp, kd, weight
FallDownState: uint32 fall_down_state, bool is_recovery_available
```

## 4. JointIndexK1 — exact 22-joint order (from the robot's own `b1_api_const.hpp`)

| Idx | Joint | Idx | Joint | Idx | Joint |
|---|---|---|---|---|---|
| 0 | kHeadYaw | 8 | kRightElbowPitch | 16 | kRightHipPitch |
| 1 | kHeadPitch | 9 | kRightElbowYaw | 17 | kRightHipRoll |
| 2 | kLeftShoulderPitch | 10 | kLeftHipPitch | 18 | kRightHipYaw |
| 3 | kLeftShoulderRoll | 11 | kLeftHipRoll | 19 | kRightKneePitch |
| 4 | kLeftElbowPitch | 12 | kLeftHipYaw | 20 | kCrankUpRight |
| 5 | kLeftElbowYaw | 13 | kLeftKneePitch | 21 | kCrankDownRight |
| 6 | kRightShoulderPitch | 14 | kCrankUpLeft | | |
| 7 | kRightShoulderRoll | 15 | kCrankDownLeft | | |

`motor_state_parallel[i]` follows this order. Crank joints (14/15, 20/21) are the knee
parallel mechanism — related to the vendor's motor-side Kd warning
(`Kd = 2·ζ·J_eq·2πf_n`, NOT the training-sim Kd).

## 5. Live sample at probe time

- Robot lying down (IMU pitch ≈ −1.43 rad, acc ≈ x-heavy), `fall_down_state: 2` (HAS_FALLEN —
  latched from being laid/strapped down; was IS_READY(0) at the 2026-12-02 read-only probe
  before the stand-session)
- All 22 parallel motors `mode: 0`, temps 32–41 °C, `lost: 0`

## 6. RPC probe results (2026-12-02, on stand — `probe_rpc.py`)

Robot identity: **Booster K1 Education**, serial 01012025110057, nickname "Booster K1_272",
firmware `1.8.1.2-release-02884-2026-10-15-global`.

| Finding | Value | Board consequence |
|---|---|---|
| RPC round-trip | `status: 0` (in resp **`header` JSON**, not a msg field) | parse `json.loads(resp.header)["status"]` — 0 = success |
| `RpcRespMsg` fields | `string uuid, header, body` (identical to req) | correlate strictly by `uuid` |
| `GetMode` (2017) body | `{"mode": int}` | mode queries work reliably |
| `GetStatus` (2018) body | `{"current_mode": int, "current_body_control": int, "current_actions": []}` | **`current_body_control` is the real engagement indicator** (1 = kDamping controller active); mode value alone can change without motors engaging |
| `ChangeMode` kPrepare from prone | **accepted (mode→1) but motors NEVER engaged** (motor_modes stayed [0], no motion, pitch unchanged) | prepare posture controller refuses to act when `fall_down_state = HAS_FALLEN` — the board's ARM sequence must verify upright posture (or `GetUp` first) and must NOT trust `GetMode` alone |
| `ChangeMode` kDamping | always accepted, mode→0 verified | reliable safety exit path |
| RPC env sourcing | needs BOTH `/opt/booster/BoosterRos2/install/local_setup.bash` (booster_msgs) AND `/opt/booster/BoosterRos2Interface/install/setup.bash` (booster_interface) | board launch script must source both |
| rclpy exit crash | spin-thread + `destroy_node()` race → core dump; fixed by `rclpy.shutdown()` → `join` → `destroy_node()` | pattern for the board node teardown |

## 7. Open items (bring-up day)

1. `ChangeMode` kCustom (3) + `/joint_ctrl` publisher leg — needs the board's own publisher
   (that IS the bring-up); publish with `weight=0` first frame
2. `GetUp` (2008) semantics from prone — needed if the board must self-recover a fallen robot
   (NOT probed: get-up motion against stand straps is a user decision)
3. `/remote_controller_state` payload + e-stop button semantics (no remote connected at probe)
4. Serial vs parallel motor_cmd population for K1 (publish PARALLEL first per vendor docs)
5. `prepare_state` posture + gains (extract from booster_deploy `k1.py` — DONE, see
   `policies/_template/policy.json`)

## 8. Board bring-up lessons (2026-12-02, smoke-tested live on the robot)

Verified live: board node boots, web GUI + SSE reachable from the laptop, low_state
telemetry ~300–470 Hz with all 22 joints, LOAD of a TorchScript policy
(obs 33 → 12 actions) via REST, ARM correctly refused without `--stand-secured`
with a persistent warning, DAMP works pre-load and via the command queue.
`policies/test_hold/` on the robot is a jit.trace zeros-model created for this
smoke test — regenerate anytime, do not deploy a real policy over it blindly.

Hard-won implementation lessons (all cost a debug cycle — do not relearn):

1. **rclpy `Node.handle` is a property** (node.py:307/318). A subclass method named
   `handle` shadows it and crashes `Node.__init__` at `with self.handle:` with
   `AttributeError: __enter__`. The board's web dispatch is therefore called
   `web_command`.
2. **RPC response callback must not take the caller's mutex.** `_rpc` holds its lock
   while waiting for the response; the callback storing the response needs the same
   lock → self-deadlock, symptom: every RPC "no response". Callback stores with a
   plain (GIL-atomic) assignment.
3. **The RPC topic carries foreign traffic.** The fleet relays poll `GetRobotInfo` and
   the responses (random vendor uuids) appear on `/LocoApiTopicResp` continuously.
   Correlate by uuid — the vendor echoes the requester's uuid (verified), single-shot
   "any response" matching would grab foreign bodies.
4. **ROS msg numerics arrive as numpy float32** — cast to `float()`/`int()` before
   `json.dumps` (TypeError otherwise).
5. **`torch.jit.script` fails on inline `-c` code** ("could not get source") — use
   `torch.jit.trace` for synthetic checkpoints.
6. **`pkill -f` self-match over SSH**: a pattern like `board_node.py` matches the
   remote shell's own command line (the nohup segment contains the same string) and
   kills the session. Use the PID file (`scripts/launch_board.sh`) — and the
   `stop`→`start` sequence needs a 1 s settle before re-binding port 8077.

## 9. Custom-mode entry recipe + SERIAL command space (2026-12-03, booster_deploy source audit)

Why a naive ChangeMode(3) fails — the vendor sequence
(`booster_deploy/controllers/booster_robot_controller.py`) requires ALL of:

1. **Upright posture** — vendor refuses Custom if projected gravity z > −0.5
   (robot must be standing, not fallen).
2. **`/joint_ctrl` must have a subscriber** — the firmware's low-level controller
   only subscribes when ready; vendor loops on `get_subscription_count() == 0`.
3. **PRIMED hold command before switching** — publish ONE `/joint_ctrl` hold at the
   CURRENT joint pos with prepare kp/kd; the low-level controller RETAINS this
   command across the Custom transition until the policy's first action. Entering
   Custom without a primed command = robot stiffens at whatever the firmware last
   had (or nothing).
4. **ChangeMode(3)** via RPC, then verify via `GetStatus.current_mode == 3` —
   NOT `current_body_control` (in Custom the body-control field is not reliably
   kCustom; the vendor checks current_mode only).
5. After entry: interpolation to the prepare pose happens INSIDE Custom mode
   (in Damping the firmware ignores /joint_ctrl, so pre-entry interpolation is
   physically ineffective and would snap on entry).

**SERIAL vs PARALLEL command space (the big one):** the K1's knees/ankles are
parallel-linkage mechanisms. `LowCmd.cmd_type` selects the interpretation:
- `CMD_TYPE_SERIAL (1)` = **joint space** (firmware converts through the linkage
  model) — this is what the vendor deploys with, and what RL policies speak.
- `CMD_TYPE_PARALLEL (0)` = actuator/motor space.
The board's obs must likewise read `motor_state_serial` (joint space), matching
the training sim. Vendor also: `weight = 0.0` (never changed), `/joint_ctrl`
QoS RELIABLE depth 1. Vendor RPC path is the `/booster_rpc_service` ROS 2
service; the `/LocoApiTopicReq` topic RPC reaches the same loco service and
works equally (all our probes used it).

**Exit semantics — never damp a stiff robot (live-lesson 2026-12-03):** when
Custom is left (operator switches to kPrepare via remote/app, or an arm-phase
engage times out), the board must NOT send `ChangeMode(0)` — that drops a
standing robot from a stiff vendor controller into limp damping mid-stance.
Correct behavior: disarm quietly (stop publishing /joint_ctrl, board to IDLE)
and leave the mode untouched. `ChangeMode(0)` is reserved for genuine
in-control emergencies (stale low_state, fall, over-temp during PLAYING) and
the explicit DAMP button. Process shutdown while publishing exits to
kWalking first (booster_deploy `exit_mode` default), damping only as fallback.

**Joystick mapping (vendor K1 product manual, joystick-control page):** the
vendor firmware reserves ALL face buttons (A=Shake Hand, B=Wave, X=Ultraman,
Y=Respect under WALK), every L2/R2/L/R combo (agents, soccer, dances,
L2+Start=PREP, L2+Back=DAMP, R2+A=WALK), and the dpad (head). The board's
remote controls therefore live ONLY in vendor-unused combinations (user
decision 2026-12-03):
- **R2 + Start = ARM** (custom-mode chain → auto-play) — mirrors the vendor
  mode-button style; order-independent edge detection, fires once per press
- **RS click = zero commands**
- sticks unchanged (left = vx/vy locomotion, right = vyaw rotation — already
  the vendor's own layout, deadzone 0.1)
- The vendor's L2+Back (DAMP) stays the physical e-stop; L2+Start (PREP)
  cleanly disarms the board without damping (see exit semantics above).

All of the above is implemented in the board's ARM sequence
(`board_node.py` PREPARING branch) since 2026-12-03.

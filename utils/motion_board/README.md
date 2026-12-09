# K1 Motion Board

Standalone tool to play RL-trained locomotion policies (TorchScript/ONNX) on the
Booster K1 via the vendor low-level interface. Not part of the ROS2K soccer
stack — Custom-mode RL playback and soccer Walking/Soccer-mode moves are
mutually exclusive operating modes.

**Probed hardware facts (read first):** `docs/k1_lowlevel_facts.md`
**Plan + probe protocol:** `scripts/probe_rpc.py` (GATE 0, executed 2026-12-02)

## Architecture

Runs as ONE Python process ONBOARD the K1 (`ssh k1` → `booster@192.168.50.23`):

```
rclpy node (control loop at policy rate)
  sub /low_state (booster_interface/LowState, ~300 Hz, TRANSIENT_LOCAL)
  sub /fall_down, /LocoApiTopicResp
  pub /joint_ctrl (booster_interface/LowCmd, BEST_EFFORT — firmware is the only subscriber)
  pub /LocoApiTopicReq (booster_msgs/RpcReqMsg — ChangeMode)
stdlib web server (REST + SSE at 10 Hz) → GUI in the laptop browser
```

Safety state machine: `IDLE → PREPARING → ARMED → PLAYING`, any fault →
`FAULT` → `ChangeMode(kDamping)`. Watchdogs: low_state staleness (rate-based —
LowState has NO timestamp), fall-down, motor temperature, firmware leaving
Custom mode (GetStatus poll). ARM is rejected unless upright +
`fall_down_state == IS_READY` (probed 2026-12-02: prepare from prone reports
mode=1 while motors never engage — mode value alone is not engagement;
`GetStatus.current_body_control == 6` is verified after `ChangeMode(3)`).

## Quick start

```bash
# 1) laptop: deploy to the robot
utils/motion_board/scripts/deploy_to_k1.sh

# 2) robot: launch (ARM requires --stand-secured)
ssh k1
source /opt/booster/BoosterRos2/install/local_setup.bash
source /opt/booster/BoosterRos2Interface/install/setup.bash
python3 ~/motion_board/backend/board_node.py --stand-secured

# 3) laptop browser
http://192.168.50.23:8077
```

## Policy packages

Copy `policies/_template/`, then fill `policy.json` from YOUR training
framework's deploy config. All vendor K1 reference values (joint order,
gains, prepare pose) are pre-filled from booster_deploy `K1_CFG` — do not
guess them. Checkpoint suffix selects the backend: `.pt/.jit/.torchscript`
→ TorchScript, `.onnx` → ONNX Runtime (CPU provider, deterministic latency).
Both torch 2.7.0 and onnxruntime-gpu 1.22.0 are already installed on the robot.

The joint map (`policy_joint_to_k1_index`) uses `JointIndexK1` order (22
joints — see `docs/k1_lowlevel_facts.md` §4). Joints not driven by the policy
are held at `default_joint_pos` with `hold_joints` gains.

## Files

| Path | What |
|---|---|
| `backend/board_node.py` | rclpy node + control loop + RPC + web glue (runs on robot) |
| `backend/policy_config.py` | policy.json schema + validation (pure Python) |
| `backend/policy_engine.py` | JIT/ONNX backends, obs builder, action processing |
| `backend/safety.py` | state machine + watchdogs (pure logic) |
| `backend/web_server.py` | stdlib HTTP + SSE (no aiohttp dependency) |
| `backend/trace_logger.py` | JSONL run traces → `logs/policy_trace_<run_id>.jsonl` |
| `gui/index.html` | single-file web GUI (vanilla JS, no build step) |
| `policies/_template/` | policy package template with vendor K1 reference values |
| `scripts/probe_rpc.py` | GATE 0 RPC probe (ran 2026-12-02) |
| `scripts/deploy_to_k1.sh` | rsync deploy |
| `tests/` | 29 fast unit tests (config/safety/engine — no rclpy needed) |

## Tests

```bash
cd utils/motion_board && python3 -m pytest tests/ -q
```

## Open items (bring-up day)

- kCustom + `/joint_ctrl` live leg (needs an upright robot + a real checkpoint —
  first `/joint_ctrl` frame publishes with full gains after the prepare-pose
  interpolation; consider a `weight=0` dry-run variant on the stand)
- `/remote_controller_state` e-stop semantics (no remote connected at probe)
- Placeholder `joint_limits_rad` — verify against booster_assets `K1_22dof.urdf`
  before first PLAY
- `GetUp` (api 2008) recovery path — user decision (straps vs get-up motion)

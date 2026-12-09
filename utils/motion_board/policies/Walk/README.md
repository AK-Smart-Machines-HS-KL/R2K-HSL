# Walk — mjlab AMP velocity policy (K1)

**Checkpoint:** `2026-11-28_23-41-37.onnx` (obs-normalizer baked inside the graph)
**Training:** `Mjlab-Velocity-Flat-Amp-DA-Muon-Booster-K1` (mjlab + booster_mjlab,
30k iters, 4096 envs, AMP + LAFAN motion resets, left/right data augmentation,
Muon optimizer), trained on zwo028-RLMaker 2026-11-28.
Training configs: `params/env.yaml`, `params/agent.yaml`.
The full-training checkpoint (`model_29999.pt`) and the TensorBoard event log are
NOT in git (`.gitignore`: training artifacts) — keep copies with the training
run if needed; the board only needs the ONNX.

## policy.json provenance (every value has a source)

| Field | Source |
|---|---|
| `policy_joint_to_k1_index` = identity | mjlab `k1.xml` joint order == `JointIndexK1` (github.com/IntelligentRoboticsLab/booster_mjlab); cross-verified against the ONNX obs-normalizer mirror statistics (every L/R pair mirrors) |
| `rate_hz` = 50 | env.yaml `decimation 4` × mujoco `timestep 0.005` |
| `default_joint_pos` = HOME keyframe | k1_constants `HOME_KEYFRAME` / env.yaml init_state (knee 0.8 crouch, arms at sides) |
| `action.scale` (per-joint vector) | env.yaml `actions.joint_pos.scale` |
| `action.kp/kd` | env.yaml actuator gains (head 4/0.25, shoulder+elbow 10/1.0, hip+knee 80/4.0, ankle 50/2.0) |
| `obs.blocks` order + scales | env.yaml actor terms: ang_vel, gravity, joint_pos_rel, joint_vel_rel, last_action, twist — all raw (`scale: null`), total 75 = ONNX input |
| `imu_gravity` scale −1.0 | mjlab gravity is (0,0,−1) upright; confirmed via ONNX normalizer mean (slot 5 ≈ −0.996) |
| `joint_limits_rad` | mjlab `k1.xml` joint ranges |
| `commands` maxes | conservative vs env.yaml curriculum final stage (vx −1.5..1.75, vy/wz ±1.75) |
| `clip_rad` 2.0 | runner `clip_actions: null` → board-side safety net only |

## Validation status (2026-12-02, robot in damping, zero /joint_ctrl publishing)

- LOAD on robot: `obs_dim=75, joints=22, rate=50.0 Hz` — ONNX shape probe passed
- Live-telemetry dry-run: obs finite, blocks at expected offsets, targets within limits
  (robot was lying → knee-action saturation is expected out-of-distribution behavior)
- Synthetic HOME-pose obs: gravity convention proven (wrong sign ⇒ violent actions —
  not observed); standing equilibrium bounded (mean |a| 0.33, max deviation 0.29 rad);
  vx=+0.5 and pitch=+0.15 perturbations stay bounded

## Bring-up (next session, robot UPRIGHT on stand)

1. `./scripts/launch_board.sh start --stand-secured`
2. GUI: LOAD Walk → ARM (prepare = HOME pose, 1 s interpolation, training gains) →
   verify hold on stand → PLAY (zero commands first, 0.5 s action blend-in) →
   teleop steps of 0.1 m/s
3. Watch GUI joint panel: knees should sit near 0.8 rad in the hold; any joint
   running to a limit at ARM means a config transcription error — DAMP immediately.

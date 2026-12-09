#!/usr/bin/env python3
"""K1 motion board node — RL policy playback on the Booster K1 low-level interface.

Runs ONBOARD the K1 (ssh k1), single process:

  rclpy node (control loop at policy rate)
    sub /low_state, /fall_down, /LocoApiTopicResp
    pub /joint_ctrl (sole publisher — firmware is the only subscriber), /LocoApiTopicReq
  stdlib web server (REST + SSE at 10 Hz) serving the GUI to the laptop browser

Usage ON THE ROBOT:
  source /opt/booster/BoosterRos2/install/local_setup.bash
  source /opt/booster/BoosterRos2Interface/install/setup.bash
  python3 board_node.py --policies-dir ~/motion_board/policies --stand-secured

Safety model (facts from utils/motion_board/docs/k1_lowlevel_facts.md):
  - /joint_ctrl takes effect ONLY in Custom mode; always end in Damping.
  - low_state has NO timestamp -> staleness watchdog is wall-clock based.
  - mode value alone is not engagement: GetStatus.current_body_control==kCustom(6)
    is verified after ChangeMode(3) (probed 2026-12-02: kPrepare from prone
    reports mode=1 while motors never engage).
  - ARM is rejected unless the robot is upright and fall_down_state==IS_READY.
"""
import argparse
import json
import os
import queue
import sys
import threading
import time
import uuid as uuid_mod

try:
    import rclpy
    from rclpy.node import Node
    from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy
    from rclpy.executors import MultiThreadedExecutor
    from rclpy.callback_groups import ReentrantCallbackGroup
    from booster_msgs.msg import RpcReqMsg, RpcRespMsg
    from booster_interface.msg import (LowState, LowCmd, MotorCmd, FallDownState,
                                       RemoteControllerState)
except ImportError as e:
    print(f"FATAL: ROS 2 / booster msgs not sourced. On the K1 run:\n"
          f"  source /opt/booster/BoosterRos2/install/local_setup.bash\n"
          f"  source /opt/booster/BoosterRos2Interface/install/setup.bash\n{e}")
    sys.exit(1)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from backend.policy_config import load_policy_config, discover_policies, ConfigError, K1_JOINT_COUNT
from backend.policy_engine import (PolicyEngine, load_backend, ramp_command,
                                    ramp_toward, remote_stick_to_cmd,
                                    remote_button_routes, KEY_AXIS_MAP,
                                    REMOTE_BUTTON_FIELDS,
                                    REMOTE_RAMP_ACCEL, REMOTE_RAMP_DECEL)
from backend.safety import (BoardStateMachine, Watchdog, SafetyError,
                            STATE_IDLE, STATE_PREPARING, STATE_ARMED, STATE_PLAYING, STATE_FAULT,
                            FALL_IS_READY)
from backend.trace_logger import TraceLogger, new_run_id
from backend.web_server import start_web_server

API_CHANGE_MODE = 2000
API_GET_MODE = 2017
API_GET_STATUS = 2018
MODE_DAMPING = 0
MODE_PREPARE = 1
MODE_WALKING = 2
MODE_CUSTOM = 3
BODY_CONTROL_PREPARE = 2

# Vendor K1 custom-mode control path (booster_deploy booster_robot_controller.py,
# verified 2026-12-03): commands go out as CMD_TYPE_SERIAL (joint space — the
# firmware converts to motor space through the knee/ankle parallel linkage),
# obs are read from motor_state_serial, weight stays 0.0.
# Mode graph (live-probed 2026-12-03): Damping -> Custom is REFUSED; the legal
# path is Damping -> kPrepare (vendor controller engages, motors leave mode 0)
# -> Custom. From kWalking the vendor X button enters Custom directly.
CMD_TYPE_SERIAL = 1
MOTOR_CMD_WEIGHT = 0.0
CHANGE_MODE_MAX_ATTEMPTS = 3
CHANGE_MODE_ATTEMPT_INTERVAL_S = 0.5
PREPARE_ENGAGE_TIMEOUT_S = 5.0

ARM_PHASE_IDLE = "idle"
ARM_PHASE_TO_PREPARE = "to_prepare"
ARM_PHASE_PREPARE_WAIT = "prepare_wait"
ARM_PHASE_TO_CUSTOM = "to_custom"
ARM_PHASE_CUSTOM_WAIT = "custom_wait"
ARM_PHASE_INTERP = "interp"

REMOTE_CMD_TIMEOUT_S = 3.0
RPC_TIMEOUT_S = 2.0
CUSTOM_ENGAGE_TIMEOUT_S = 3.0
STATUS_POLL_TICKS = 50
LOW_STATE_RATE_WINDOW_S = 3.0
DEFAULT_PORT = 8077
TELEMETRY_KEYS = 10


class MotionBoardNode(Node):
    def __init__(self, args):
        super().__init__("motion_board")
        self.args = args
        self.machine = BoardStateMachine()
        self.cfg = None
        self.engine = None
        self.watchdog = None
        self.run_id = None
        self.trace = None

        self._queue = queue.Queue()
        self._tick_lock = threading.Lock()
        self._sub_cb_group = ReentrantCallbackGroup()
        self._rpc_lock = threading.Lock()
        self._resp_event = threading.Event()
        self._resp = None
        self._low_lock = threading.Lock()
        self._low = None
        self._low_time = None
        self._low_times = []
        self._fall = None
        self._cmd = {"vx": 0.0, "vy": 0.0, "vyaw": 0.0}
        self._held_keys = set()
        self._remote_last_seen = None
        self._remote_cmd = {"vx": 0.0, "vy": 0.0, "vyaw": 0.0}
        self._remote_buttons = frozenset()
        self._hold_pose = None
        self._prime_pose = None
        self._interp_from = None
        self._interp_started = None
        self._arm_phase = ARM_PHASE_IDLE
        self._change_attempts = 0
        self._last_change_attempt = None
        self._phase_started = None
        self._last_change_error = None
        self._last_tick_time = None
        self._tick_durations = []
        self._status_tick_counter = 0
        self._cmd_warnings = []
        self._watchdog_warnings = []
        self._last_cmd_kp = None

        low_qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.low_sub = self.create_subscription(LowState, "/low_state", self._low_cb, low_qos,
                                                callback_group=self._sub_cb_group)
        self.fall_sub = self.create_subscription(FallDownState, "/fall_down", self._fall_cb, low_qos,
                                                 callback_group=self._sub_cb_group)
        joint_qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                               durability=DurabilityPolicy.VOLATILE)
        self.cmd_pub = self.create_publisher(LowCmd, "/joint_ctrl", joint_qos)
        self.rpc_pub = self.create_publisher(RpcReqMsg, "/LocoApiTopicReq", 10)
        self.rpc_sub = self.create_subscription(RpcRespMsg, "/LocoApiTopicResp", self._resp_cb, 10,
                                                callback_group=self._sub_cb_group)
        self.remote_sub = self.create_subscription(RemoteControllerState,
                                                   "/remote_controller_state",
                                                   self._remote_cb, 10,
                                                   callback_group=self._sub_cb_group)
        self.timer = None

    # ---------- ROS callbacks ----------

    def _low_cb(self, msg):
        now = time.monotonic()
        with self._low_lock:
            self._low = msg
            self._low_time = now
            self._low_times.append(now)
            self._low_times = [t for t in self._low_times if now - t <= LOW_STATE_RATE_WINDOW_S]

    def _fall_cb(self, msg):
        self._fall = msg

    def _remote_cb(self, msg):
        """Booster remote, vendor-collision-free mapping (vendor K1 manual:
        A/B/X/Y are firmware skills, L2+Start=PREP, L2+Back=DAMP, R2+A=WALK).
        Board controls live only in vendor-UNUSED combinations: R2+Start =
        ARM (custom-mode chain), RS click = zero commands. Sticks: left
        vx/vy, right vyaw, deadzone 0.1 (matches vendor locomotion layout).
        Topic is event-driven; stick values persist between events and
        expire via REMOTE_CMD_TIMEOUT_S."""
        now = time.monotonic()
        self._remote_last_seen = now
        cmd_max = self.cfg.cmd_max if self.cfg is not None else [1.0, 0.75, 1.0]
        self._remote_cmd = remote_stick_to_cmd(float(msg.lx), float(msg.ly),
                                               float(msg.rx), cmd_max)
        cur_down = frozenset(name for name in REMOTE_BUTTON_FIELDS
                             if bool(getattr(msg, name)))
        for route in remote_button_routes(self._remote_buttons, cur_down):
            self._queue.put((route, {"source": "remote"}))
        self._remote_buttons = cur_down

    def _resp_cb(self, msg):
        # GIL-atomic assignment; must NOT take _rpc_lock (the _rpc caller
        # holds it while waiting — a lock here deadlocks the callback,
        # probed 2026-12-02 as "ChangeMode: no response").
        self._resp = msg
        self._resp_event.set()

    # ---------- RPC ----------

    def _rpc(self, api_id, body, timeout=RPC_TIMEOUT_S):
        # _rpc_lock serializes concurrent callers; the response callback stores
        # without locking (see _resp_cb). Foreign responses (the fleet relays
        # poll GetRobotInfo on the same topic) are filtered by uuid.
        with self._rpc_lock:
            self._resp = None
            self._resp_event.clear()
            req = RpcReqMsg()
            req.uuid = f"board_{uuid_mod.uuid4().hex[:12]}"
            req.header = json.dumps({"api_id": api_id})
            req.body = json.dumps(body)
            sent_uuid = req.uuid
            self.rpc_pub.publish(req)

            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                self._resp_event.wait(timeout=max(deadline - time.monotonic(), 0.01))
                resp = self._resp
                self._resp_event.clear()
                if resp is None:
                    continue
                resp_uuid = getattr(resp, "uuid", None)
                if resp_uuid is None or resp_uuid == "" or resp_uuid == sent_uuid:
                    return resp
            return None

    def change_mode(self, mode):
        resp = self._rpc(API_CHANGE_MODE, {"mode": mode})
        if resp is None:
            return False, "ChangeMode: no response"
        status = json.loads(resp.header or "{}").get("status", None)
        if status != 0:
            return False, f"ChangeMode(mode={mode}) status={status}"
        return True, "ok"

    def get_status(self):
        resp = self._rpc(API_GET_STATUS, {})
        if resp is None:
            return None
        try:
            return json.loads(resp.body or "{}")
        except ValueError:
            return None

    # ---------- Web-facing board interface ----------

    def snapshot(self):
        with self._low_lock:
            low = self._low
            low_time = self._low_time
            low_times = list(self._low_times)
        now = time.monotonic()
        rate = 0.0
        if low_times and len(low_times) > 1 and now - low_times[0] > 0.0:
            rate = (len(low_times) - 1) / (low_times[-1] - low_times[0])
        if low_time is None:
            stale = True
        elif self.cfg is not None:
            stale = (now - low_time) > self.cfg.low_state_timeout_s * 4
        else:
            stale = (now - low_time) > 1.0
        data = {
            "state": self.machine.state,
            "arm_phase": self._arm_phase,
            "tick_age_ms": round((time.monotonic() - self._tick_durations[-1]) * 1000, 0)
                           if self._tick_durations else None,
            "fault_reason": self.machine.fault_reason,
            "seconds_in_state": round(self.machine.seconds_in_state(), 2),
            "stand_secured": self.args.stand_secured,
            "policies": sorted(discover_policies(self.args.policies_dir).keys()),
            "policy": None,
            "joints": None,
            "cmd": dict(self._cmd),
            "remote": {
                "active": self._remote_last_seen is not None
                          and time.monotonic() - self._remote_last_seen <= REMOTE_CMD_TIMEOUT_S,
                "last_seen_s": round(time.monotonic() - self._remote_last_seen, 2)
                               if self._remote_last_seen is not None else None,
                "target": dict(self._remote_cmd),
                "buttons": sorted(self._remote_buttons),
            },
            "telemetry": {
                "low_state_hz": round(rate, 1),
                "low_state_stale": bool(stale),
                "fall_down_state": self._fall.fall_down_state if self._fall else None,
                "loop_hz": round(self._loop_hz(), 1),
                "warnings": self._cmd_warnings + self._watchdog_warnings,
            },
            "run": {"id": self.run_id,
                    "trace_records": self.trace.records_written if self.trace else 0},
        }
        if low is not None and len(low.motor_state_serial) == K1_JOINT_COUNT:
            temps = [m.temperature for m in low.motor_state_serial]
            data["joints"] = [
                {"q": float(m.q), "dq": float(m.dq), "temperature": int(m.temperature),
                 "lost": int(m.lost),
                 "kp": self._last_cmd_kp[i] if self._last_cmd_kp else 0.0}
                for i, m in enumerate(low.motor_state_serial)]
            data["telemetry"].update({
                "roll": round(float(low.imu_state.rpy[0]), 3),
                "pitch": round(float(low.imu_state.rpy[1]), 3),
                "temp_min": int(min(temps)), "temp_max": int(max(temps)),
                "motor_modes": sorted({m.mode for m in low.motor_state_serial}),
            })
        if self.cfg is not None:
            data["policy"] = {
                "name": self.cfg.name,
                "rate_hz": self.cfg.rate_hz,
                "obs_dim": self.cfg.obs_dim,
                "policy_joint_count": self.cfg.policy_joint_count,
            }
        return data

    def web_command(self, route, payload):
        """Web-facing command dispatch. NOTE: must not be named 'handle' —
        rclpy Node defines 'handle' as a property (probed the hard way 2026-12-02)."""
        if route == "damp" and self.cfg is None:
            ok, msg = self.change_mode(MODE_DAMPING)
            return ok, f"pre-load damp: {msg}"
        if route == "load":
            return self._load_policy(payload.get("policy"))
        if route == "teleop":
            return self._teleop(payload)
        if route in ("arm", "play", "stop", "damp", "cmd_zero"):
            self._queue.put((route, payload))
            return True, f"{route} queued"
        return False, f"unknown route {route}"

    def _load_policy(self, name):
        if self.machine.state != STATE_IDLE:
            return False, "unload/damp first (state must be IDLE to load)"
        policies = discover_policies(self.args.policies_dir)
        if name not in policies:
            return False, f"no policy package '{name}' (have: {sorted(policies)})"
        try:
            cfg = load_policy_config(policies[name])
            backend = load_backend(cfg.package_path(cfg.policy_file), cfg.obs_dim,
                                   cfg.policy_joint_count)
            engine = PolicyEngine(cfg, backend)
        except (ConfigError, ValueError, OSError, RuntimeError, ImportError) as e:
            return False, f"load failed: {e}"
        self.cfg = cfg
        self.engine = engine
        self.watchdog = Watchdog(cfg)
        if self.timer is not None:
            self.timer.cancel()
        self.timer = self.create_timer(1.0 / cfg.rate_hz, self._control_tick)
        return True, (f"loaded {cfg.name}: obs_dim={cfg.obs_dim}, "
                      f"joints={cfg.policy_joint_count}, rate={cfg.rate_hz} Hz")

    def _teleop(self, payload):
        if self.cfg is None:
            return False, "load a policy first"
        key = payload.get("key")
        event = payload.get("event", "down")
        if key == "space":
            self._cmd = {"vx": 0.0, "vy": 0.0, "vyaw": 0.0}
            self._held_keys.clear()
            return True, "commands zeroed"
        if key not in KEY_AXIS_MAP:
            return False, f"unknown key {key}"
        if event == "down":
            self._held_keys.add(key)
        elif event == "up":
            self._held_keys.discard(key)
        else:
            return False, f"unknown event {event}"
        return True, "ok"

    # ---------- Control loop ----------

    def _loop_hz(self):
        if len(self._tick_durations) < 2:
            return 0.0
        span = self._tick_durations[-1] - self._tick_durations[0]
        if span <= 0.0:
            return 0.0
        return (len(self._tick_durations) - 1) / span

    def _telemetry_snapshot_locked(self):
        with self._low_lock:
            return self._low, self._low_time, self._low_times

    def _control_tick(self):
        # Re-entrancy guard: the MultiThreadedExecutor may fire the timer again
        # while a previous tick is blocked in an RPC — skip overlapping ticks.
        if not self._tick_lock.acquire(blocking=False):
            return
        try:
            self._control_tick_locked()
        finally:
            self._tick_lock.release()

    def _control_tick_locked(self):
        tick_start = time.monotonic()
        self._tick_durations.append(tick_start)
        self._tick_durations = self._tick_durations[-TELEMETRY_KEYS:]

        while not self._queue.empty():
            route, payload = self._queue.get_nowait()
            self._process_command(route)

        if self.cfg is not None:
            remote_fresh = (self._remote_last_seen is not None
                            and tick_start - self._remote_last_seen <= REMOTE_CMD_TIMEOUT_S)
            if remote_fresh:
                self._cmd = ramp_toward(self._cmd, self._remote_cmd,
                                        self.cfg.cmd_max, 1.0 / self.cfg.rate_hz,
                                        accel=REMOTE_RAMP_ACCEL,
                                        decel=REMOTE_RAMP_DECEL)
            else:
                self._cmd = ramp_command(self._cmd, self._held_keys,
                                         self.cfg.cmd_max, 1.0 / self.cfg.rate_hz)

        low, low_time, low_times = self._telemetry_snapshot_locked()
        max_temp = None
        fall_state = self._fall.fall_down_state if self._fall else None
        if low is not None and len(low.motor_state_serial) == K1_JOINT_COUNT:
            max_temp = max(m.temperature for m in low.motor_state_serial)

        faults = self.watchdog.check(tick_start, low_time, fall_state, max_temp) \
            if self.machine.is_active() else []
        for f in faults:
            self._trigger_fault(f)
        self._watchdog_warnings = self.watchdog.warnings(max_temp)

        if self.machine.is_publishing():
            self._publish_control(low)

        if self.machine.is_active():
            self._status_tick_counter += 1
            if self._status_tick_counter >= STATUS_POLL_TICKS:
                self._status_tick_counter = 0
                status = self.get_status()
                if status is not None and int(status.get("current_mode", -1)) != MODE_CUSTOM:
                    # Operator/vendor switched us out of Custom (e.g. remote to
                    # kPrepare). The vendor controller owns the robot and is
                    # holding it stiff — NEVER send ChangeMode(0) here, that
                    # would drop a standing robot into damping (live-lesson
                    # 2026-12-03). Disarm quietly and stay in the vendor mode.
                    self._trigger_fault(
                        f"firmware left Custom mode (current_mode="
                        f"{status.get('current_mode')}) — board disarmed "
                        f"without damping, vendor controller keeps the robot",
                        force_damping=False)

        if self.trace is not None:
            self.trace.log(self._trace_record(low, tick_start))

    def _process_command(self, route):
        try:
            if route in ("arm", "play", "stop") and self.cfg is None:
                self._cmd_warnings = [f"{route} refused: no policy loaded"]
                return
            if route == "arm":
                self._cmd_arm()
            elif route == "play":
                self.machine.command("play")
                self._hold_pose = list(self.cfg.prepare_joint_pos)
            elif route == "stop":
                if self.machine.state == STATE_PLAYING:
                    self._cmd = {"vx": 0.0, "vy": 0.0, "vyaw": 0.0}
                    self._held_keys.clear()
                    self._cmd_warnings = ["commands zeroed — policy keeps "
                                          "balancing in place"]
            elif route == "damp":
                self.machine.command("damp")
                self._execute_damping()
            elif route == "cmd_zero":
                self._cmd = {"vx": 0.0, "vy": 0.0, "vyaw": 0.0}
        except SafetyError as e:
            self._cmd_warnings = [str(e)]

    def _cmd_arm(self):
        if not self.args.stand_secured:
            self._cmd_warnings = ["arm refused: process not started with --stand-secured"]
            return
        low, _, _ = self._telemetry_snapshot_locked()
        fall_state = self._fall.fall_down_state if self._fall else None
        if low is None:
            self._cmd_warnings = ["arm refused: no low_state yet"]
            return
        if fall_state is not None and fall_state != FALL_IS_READY:
            self._cmd_warnings = [f"arm refused: fall_down_state={fall_state} (not upright)"]
            return
        if not self.watchdog.is_upright(low.imu_state.rpy[0], low.imu_state.rpy[1]):
            self._cmd_warnings = [f"arm refused: not upright "
                              f"(roll={low.imu_state.rpy[0]:+.2f}, pitch={low.imu_state.rpy[1]:+.2f})"]
            return
        self._prime_pose = self._current_q(list(self.cfg.prepare_joint_pos))
        self._change_attempts = 0
        self._last_change_attempt = None
        self._phase_started = None
        self._last_change_error = None
        self._interp_from = None
        self._interp_started = None
        self._arm_phase = ARM_PHASE_TO_PREPARE
        self.machine.command("arm")
        self.run_id = new_run_id(self.cfg.name)
        self.trace = TraceLogger(self.args.log_dir, self.run_id)

    def _current_q(self, fallback):
        low, _, _ = self._telemetry_snapshot_locked()
        if low is None or len(low.motor_state_serial) != K1_JOINT_COUNT:
            return fallback
        return [m.q for m in low.motor_state_serial]

    def _change_mode_limited(self, mode, now, label):
        """One rate-limited ChangeMode attempt; returns 'ok' | 'retry' | 'refused'."""
        if self._change_attempts >= CHANGE_MODE_MAX_ATTEMPTS:
            return "refused"
        if (self._last_change_attempt is not None
                and now - self._last_change_attempt < CHANGE_MODE_ATTEMPT_INTERVAL_S):
            return "retry"
        self._change_attempts += 1
        self._last_change_attempt = now
        ok, msg = self.change_mode(mode)
        if ok:
            self._phase_started = now
            return "ok"
        self._last_change_error = msg
        self._cmd_warnings = [f"{label} attempt "
                              f"{self._change_attempts}/{CHANGE_MODE_MAX_ATTEMPTS}: {msg}"]
        return "retry"

    def _publish_control(self, low):
        state = self.machine.state
        cfg = self.cfg
        now = time.monotonic()

        if state == STATE_PREPARING:
            prep_target = list(cfg.prepare_joint_pos)
            prep_kp, prep_kd = cfg.prepare_kp, cfg.prepare_kd
            zeros_tau = [0.0] * K1_JOINT_COUNT

            if self._arm_phase == ARM_PHASE_INTERP:
                t = min((now - self._interp_started) / max(cfg.prepare_interpolation_s, 0.01), 1.0)
                q = [a + t * (b - a) for a, b in zip(self._interp_from, prep_target)]
                self._publish_low_cmd(q, prep_kp, prep_kd, zeros_tau)
                if t >= 1.0:
                    self.machine.command("prepare_done")
                    self._hold_pose = prep_target
                    self._arm_phase = ARM_PHASE_IDLE
                    self._interp_started = None
                    self._interp_from = None
                    # Static PD hold cannot balance a biped — start the
                    # zero-command policy immediately (vendor semantics).
                    self.machine.command("play")
                return

            self._publish_low_cmd(self._prime_pose, prep_kp, prep_kd, zeros_tau)

            if self.cmd_pub.get_subscription_count() == 0:
                self._cmd_warnings = ["waiting: /joint_ctrl has no subscriber yet "
                                      "(firmware low-level controller not listening)"]
                return
            self._cmd_warnings = [w for w in self._cmd_warnings if "waiting" not in w]

            if self._arm_phase in (ARM_PHASE_TO_PREPARE, ARM_PHASE_TO_CUSTOM):
                status = self.get_status()
                mode = int(status.get("current_mode", -1)) if status else -1
                body = int(status.get("current_body_control", 0)) if status else 0

                if self._arm_phase == ARM_PHASE_TO_PREPARE:
                    if mode == MODE_CUSTOM:
                        self._start_interp(now)
                        return
                    if mode == MODE_PREPARE and body == BODY_CONTROL_PREPARE:
                        self._arm_phase = ARM_PHASE_TO_CUSTOM
                        self._change_attempts = 0
                        self._last_change_attempt = None
                        return
                    if mode == MODE_WALKING:
                        self._arm_phase = ARM_PHASE_TO_CUSTOM
                        self._change_attempts = 0
                        self._last_change_attempt = None
                        return
                    if status is None:
                        self._cmd_warnings = ["GetStatus: no RPC response yet "
                                             "(executor/DDS) — retrying"]
                        return
                    if mode != MODE_DAMPING:
                        self._trigger_fault(f"unsupported pre-arm mode {mode} "
                                            "(expected damping/prepare/walking)",
                                            force_damping=False)
                        return
                    result = self._change_mode_limited(MODE_PREPARE, now, "ChangeMode(kPrepare)")
                    if result == "refused":
                        self._trigger_fault(f"ChangeMode(kPrepare) refused after "
                                            f"{CHANGE_MODE_MAX_ATTEMPTS} attempts: "
                                            f"{self._last_change_error}",
                                            force_damping=False)
                    elif result == "ok":
                        self._arm_phase = ARM_PHASE_PREPARE_WAIT
                    return

                if mode == MODE_CUSTOM:
                    self._start_interp(now)
                    return
                result = self._change_mode_limited(MODE_CUSTOM, now, "ChangeMode(kCustom)")
                if result == "refused":
                    self._trigger_fault(f"ChangeMode(kCustom) refused after "
                                        f"{CHANGE_MODE_MAX_ATTEMPTS} attempts: "
                                        f"{self._last_change_error}",
                                        force_damping=False)
                    return
                if result == "ok":
                    self._arm_phase = ARM_PHASE_CUSTOM_WAIT
                return

            if self._arm_phase == ARM_PHASE_PREPARE_WAIT:
                status = self.get_status()
                mode = int(status.get("current_mode", -1)) if status else -1
                body = int(status.get("current_body_control", 0)) if status else 0
                if status is None:
                    return
                if mode == MODE_PREPARE and body == BODY_CONTROL_PREPARE:
                    self._arm_phase = ARM_PHASE_TO_CUSTOM
                    self._change_attempts = 0
                    self._last_change_attempt = None
                    self._cmd_warnings = []
                    return
                if now - self._phase_started > PREPARE_ENGAGE_TIMEOUT_S:
                    self._trigger_fault("kPrepare not engaging (current_mode="
                                        f"{mode}, body_control={body} within "
                                        f"{PREPARE_ENGAGE_TIMEOUT_S:.1f}s) — "
                                        "fall-down probe lesson: posture controller "
                                        "refuses to act unless upright",
                                        force_damping=False)
                return

            if self._arm_phase == ARM_PHASE_CUSTOM_WAIT:
                if now - self._phase_started > CUSTOM_ENGAGE_TIMEOUT_S:
                    self._trigger_fault("Custom mode not engaged (current_mode != "
                                        f"{MODE_CUSTOM} within "
                                        f"{CUSTOM_ENGAGE_TIMEOUT_S:.1f}s) — "
                                        "staying in the vendor mode, no damping",
                                        force_damping=False)
                    return
                status = self.get_status()
                if status is not None and int(status.get("current_mode", -1)) == MODE_CUSTOM:
                    self._start_interp(now)

        elif state == STATE_ARMED:
            self._publish_low_cmd(self._hold_pose, cfg.prepare_kp, cfg.prepare_kd,
                                  [0.0] * K1_JOINT_COUNT)

        elif state == STATE_PLAYING:
            low_now, _, _ = self._telemetry_snapshot_locked()
            if low_now is None:
                self._trigger_fault("no low_state during PLAYING")
                return
            q_k1 = [m.q for m in low_now.motor_state_serial]
            dq_k1 = [m.dq for m in low_now.motor_state_serial]
            obs = self.engine.build_obs(q_k1, dq_k1, list(low_now.imu_state.rpy),
                                        list(low_now.imu_state.gyro), self._cmd)
            action = self.engine.step(obs)
            q_policy = self.engine.joint_targets(action)
            alpha = 1.0
            if cfg.action_blend_in_s > 0.0:
                alpha = min(self.machine.seconds_in_state() / cfg.action_blend_in_s, 1.0)
            q = [h + alpha * (p - h) for h, p in zip(self._hold_pose, q_policy)]
            self._publish_low_cmd(q, cfg.action_kp, cfg.action_kd, cfg.action_tau_ff)

    def _publish_low_cmd(self, q_targets, kp, kd, tau):
        msg = LowCmd()
        msg.cmd_type = CMD_TYPE_SERIAL
        for i in range(K1_JOINT_COUNT):
            mc = MotorCmd()
            mc.mode = 0
            mc.q = float(q_targets[i])
            mc.dq = 0.0
            mc.tau = float(tau[i])
            mc.kp = float(kp[i])
            mc.kd = float(kd[i])
            mc.weight = MOTOR_CMD_WEIGHT
            msg.motor_cmd.append(mc)
        self._last_cmd_kp = list(kp)
        self.cmd_pub.publish(msg)

    def _exit_to_safe_mode(self):
        """Process shutdown while the board owns the robot: hand it to the
        vendor walking controller first (stiff, keeps standing — booster_deploy
        exit_mode default). Damping only as a fallback: a limp robot in mid
        stance falls (live-lesson 2026-12-03)."""
        ok, _ = self.change_mode(MODE_WALKING)
        if not ok:
            self.change_mode(MODE_DAMPING)
        if self.trace is not None:
            self.trace.log({"event": "exit_to_safe_mode",
                            "walking_ok": ok,
                            "state": self.machine.state})
            self.trace.close()
            self.trace = None
        self._cmd = {"vx": 0.0, "vy": 0.0, "vyaw": 0.0}
        self._held_keys = set()
        self._remote_cmd = {"vx": 0.0, "vy": 0.0, "vyaw": 0.0}
        self._arm_phase = ARM_PHASE_IDLE

    def _trigger_fault(self, reason, force_damping=True):
        if self.machine.force_fault(reason):
            self._execute_damping(force_damping=force_damping)

    def _execute_damping(self, force_damping=True):
        ok, msg = (True, "skipped (mode untouched)")
        if force_damping:
            ok, msg = self.change_mode(MODE_DAMPING)
        self.machine.fault_reason = self.machine.fault_reason or msg
        time.sleep(0.1)
        if self.machine.state == STATE_FAULT:
            self.machine.command("damped")
            self.machine.fault_reason = None
        self._interp_from = None
        self._interp_started = None
        self._change_attempts = 0
        self._last_change_attempt = None
        if self.trace is not None:
            self.trace.log({"event": "damping", "ok": ok, "message": msg,
                            "state": self.machine.state})
            self.trace.close()
            self.trace = None
        self._cmd = {"vx": 0.0, "vy": 0.0, "vyaw": 0.0}

    def _start_interp(self, now):
        """Custom mode engaged: begin the in-Custom interpolation from the
        primed pose to the policy prepare pose."""
        self._interp_from = list(self._prime_pose)
        self._interp_started = now
        self._hold_pose = list(self._prime_pose)
        self._arm_phase = ARM_PHASE_INTERP
        self._cmd_warnings = []
        self._change_attempts = 0
        self._last_change_attempt = None
        if self.trace is not None:
            self.trace.log({"event": "custom_engaged", "state": self.machine.state,
                            "t": round(now, 3)})

    def _trace_record(self, low, now):
        rec = {"event": None, "t": round(now, 3), "state": self.machine.state,
               "cmd": dict(self._cmd)}
        if low is not None and len(low.motor_state_serial) == K1_JOINT_COUNT:
            rec["pitch"] = round(float(low.imu_state.rpy[1]), 3)
            rec["roll"] = round(float(low.imu_state.rpy[0]), 3)
            rec["temp_max"] = int(max(m.temperature for m in low.motor_state_serial))
        return rec


def main():
    parser = argparse.ArgumentParser(description="K1 motion board node")
    here = os.path.dirname(os.path.abspath(__file__))
    parser.add_argument("--policies-dir", default=os.path.join(here, "..", "policies"))
    parser.add_argument("--log-dir", default=os.path.join(here, "..", "logs"))
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--stand-secured", action="store_true",
                        help="acknowledge the K1 is on a stand (required for ARM)")
    args = parser.parse_args()
    args.policies_dir = os.path.abspath(args.policies_dir)
    args.log_dir = os.path.abspath(args.log_dir)

    rclpy.init()
    node = MotionBoardNode(args)
    httpd = start_web_server(node, args.host, args.port)
    print(f"[motion-board] web GUI: http://<robot-ip>:{args.port} "
          f"(policies: {args.policies_dir})", flush=True)
    executor = MultiThreadedExecutor()
    executor.add_node(node)
    try:
        executor.spin()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            if node.machine.is_publishing():
                node._exit_to_safe_mode()
        except Exception:
            pass
        try:
            if rclpy.ok():
                rclpy.shutdown()
        except Exception:
            pass
        httpd.shutdown()
        try:
            node.destroy_node()
        except Exception:
            pass


if __name__ == "__main__":
    main()

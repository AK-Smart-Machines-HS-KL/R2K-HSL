#!/usr/bin/env python3
"""Sim-Firmware ROS 2 node for the Booster K1 MuJoCo bridge.

Speaks the robot firmware protocol consumed by the unmodified `board_node.py`:

  publishes  /low_state        booster_interface/LowState      (RELIABLE, TRANSIENT_LOCAL, depth 1)
             /fall_down        booster_interface/FallDownState (RELIABLE, TRANSIENT_LOCAL, depth 1)
             /LocoApiTopicResp booster_msgs/RpcRespMsg         (depth 10)
             /odometer_state   booster_interface/Odometer       (optional, 10 Hz)
  subscribes /joint_ctrl       booster_interface/LowCmd        (RELIABLE, VOLATILE, depth 1)
             /LocoApiTopicReq  booster_msgs/RpcReqMsg          (depth 10)
  service    /sim/reset        std_srvs/Trigger  (upright prepare pose, kDamping)
             /sim/push         std_srvs/Trigger  (sim-only trunk force for fall tests)

The MuJoCo physics loop runs in a dedicated thread at 200 Hz (timestep 0.005);
/low_state is published from that thread every N physics steps at
`--low-state-hz` (default 100 Hz, i.e. every 2nd step). Publishing from the
physics loop keeps the sensor stream paced by monotonic time even if rclpy
timers stall on a wall-clock step. All simulation state mutation is guarded by
one lock. See `sim_core.py` for the mode state machine and
`sim_interface_spec.md` for the protocol contract.

Run (WSL Ubuntu 22.04 / ROS 2 Humble, after sourcing the msg overlay):
  python3 sim_board_node.py --stand
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import rclpy
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from rclpy.qos import (DurabilityPolicy, HistoryPolicy, QoSProfile,
                       ReliabilityPolicy)

from booster_msgs.msg import RpcReqMsg, RpcRespMsg
from booster_interface.msg import (FallDownState, ImuState, LowCmd, LowState,
                                   MotorState, Odometer)
from std_srvs.srv import Trigger

from sim_core import (DEFAULT_MODEL, DEFAULT_POLICY_JSON, K1Sim, N_JOINTS,
                      MODE_NAMES)

API_CHANGE_MODE = 2000
API_GET_UP = 2008
API_GET_MODE = 2017
API_GET_STATUS = 2018
API_GET_ROBOT_INFO = 2022
CMD_TYPE_SERIAL = 1


class SimBoardNode(Node):
    def __init__(self, args):
        super().__init__("sim_board")
        self.args = args
        self.sim = K1Sim(model_path=args.model,
                         policy_json_path=args.policy_json,
                         stand=bool(args.stand))
        self._lock = threading.Lock()
        self._latest = self.sim.snapshot()
        self._snap_seq = 0
        self._fall_pub_state = None
        self._odom_tick = 0
        self._stop = threading.Event()
        self._thread = None
        self._cmd_count = 0
        self._cmd_rejected = 0
        self._low_pub_count = 0
        self._last_parallel_warning = 0.0
        self._phys_steps = 0
        self._phys_last_mono = None
        self._phys_max_gap_s = 0.0
        self._last_log_mono = None
        self._last_log_steps = 0

        # QoS must match board_node.py subscribers / publishers.
        low_qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST, depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL)
        joint_qos = QoSProfile(
            history=HistoryPolicy.KEEP_LAST, depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.VOLATILE)

        cb_group = ReentrantCallbackGroup()
        self.low_pub = self.create_publisher(LowState, "/low_state", low_qos)
        self.fall_pub = self.create_publisher(FallDownState, "/fall_down", low_qos)
        self.rpc_pub = self.create_publisher(RpcRespMsg, "/LocoApiTopicResp", 10)
        self.odom_pub = self.create_publisher(Odometer, "/odometer_state", 10)

        self.cmd_sub = self.create_subscription(
            LowCmd, "/joint_ctrl", self._cmd_cb, joint_qos, callback_group=cb_group)
        self.rpc_sub = self.create_subscription(
            RpcReqMsg, "/LocoApiTopicReq", self._rpc_cb, 10, callback_group=cb_group)
        self.reset_srv = self.create_service(
            Trigger, "/sim/reset", self._reset_cb, callback_group=cb_group)
        self.push_srv = self.create_service(
            Trigger, "/sim/push", self._push_cb, callback_group=cb_group)

        # /low_state is published from the physics thread every N physics
        # steps (not from a ROS timer): rclpy timers run on the wall clock, and
        # a wall-clock step (e.g. systemd-timesyncd in WSL) stalls them while
        # the physics loop keeps running -> sensor stream must not depend on it.
        phys_dt = float(self.sim.model.opt.timestep)
        self._pub_every = max(1, int(round((1.0 / phys_dt) / max(float(args.low_state_hz), 1.0))))
        self._odom_every = max(1, int(round(float(args.low_state_hz) / 10.0)))
        self._log_timer = self.create_timer(2.0, self._log_tick)

        self.get_logger().info(
            f"sim-board ready: model={os.path.basename(args.model)} "
            f"stand={'on' if args.stand else 'off'} "
            f"low_state_hz={args.low_state_hz:g} "
            f"physics_dt={self.sim.model.opt.timestep:g} s "
            f"({1.0 / self.sim.model.opt.timestep:g} Hz)")

    # ------------------------------------------------------------- lifecycle

    def start(self):
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._physics_loop,
                                        name="sim_physics", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    # ---------------------------------------------------------- physics thread

    def _physics_loop(self):
        dt = float(self.sim.model.opt.timestep)  # 0.005 s = 200 Hz
        stop = self._stop
        next_tick = time.monotonic()
        while not stop.is_set():
            try:
                with self._lock:
                    self.sim.step()
                    snap = self.sim.snapshot()
                    self._latest = snap
                    self._snap_seq += 1
                    seq = self._snap_seq
            except Exception as exc:  # never let the physics thread die silently
                self.get_logger().error(f"physics step failed: {exc}")
                stop.wait(0.1)
                continue
            if seq % self._pub_every == 0:
                try:
                    self._publish_state(snap)
                except Exception as exc:  # publishing must not kill physics
                    self.get_logger().error(f"publish failed: {exc}")
            now_mono = time.monotonic()
            if self._phys_last_mono is not None:
                gap = now_mono - self._phys_last_mono
                if gap > self._phys_max_gap_s:
                    self._phys_max_gap_s = gap
            self._phys_last_mono = now_mono
            self._phys_steps += 1
            next_tick += dt
            delay = next_tick - time.monotonic()
            if delay > 0.0:
                stop.wait(delay)
            elif delay < -0.25:
                # Falling far behind (CPU stall): drop accumulated debt.
                next_tick = time.monotonic()

    # ------------------------------------------------------- /low_state output

    def _make_motor_state(self, snap, i):
        ms = MotorState()
        ms.mode = 0
        ms.q = float(snap.q[i])
        ms.dq = float(snap.dq[i])
        ms.ddq = 0.0
        ms.tau_est = float(snap.tau_est[i])
        ms.temperature = int(self.sim.temperature_c)
        ms.lost = 0
        ms.reserve = [0, 0]
        return ms

    def _make_low_state(self, snap):
        msg = LowState()
        imu = ImuState()
        imu.rpy = [float(snap.rpy[0]), float(snap.rpy[1]), float(snap.rpy[2])]
        imu.gyro = [float(snap.gyro[0]), float(snap.gyro[1]), float(snap.gyro[2])]
        imu.acc = [float(snap.acc[0]), float(snap.acc[1]), float(snap.acc[2])]
        msg.imu_state = imu
        msg.motor_state_parallel = [self._make_motor_state(snap, i)
                                    for i in range(N_JOINTS)]
        msg.motor_state_serial = [self._make_motor_state(snap, i)
                                  for i in range(N_JOINTS)]
        return msg

    def _publish_state(self, snap):
        """Publish /low_state (+ /fall_down on change, /odometer_state 10 Hz).

        Called from the physics thread every `_pub_every` steps so the sensor
        stream is paced by the simulation loop (monotonic time), not by an
        rclpy wall-clock timer.
        """
        self.low_pub.publish(self._make_low_state(snap))
        self._low_pub_count += 1

        if snap.fall_down_state != self._fall_pub_state:
            self._fall_pub_state = snap.fall_down_state
            fall = FallDownState()
            fall.fall_down_state = int(snap.fall_down_state)
            fall.is_recovery_available = False
            self.fall_pub.publish(fall)

        self._odom_tick += 1
        if self._odom_tick >= self._odom_every:
            self._odom_tick = 0
            odom = Odometer()
            odom.x = float(snap.root_pos[0])
            odom.y = float(snap.root_pos[1])
            odom.theta = float(snap.rpy[2])
            self.odom_pub.publish(odom)

    # ---------------------------------------------------------- /joint_ctrl

    def _cmd_cb(self, msg):
        if int(msg.cmd_type) != CMD_TYPE_SERIAL:
            now = time.monotonic()
            if now - self._last_parallel_warning > 5.0:
                self._last_parallel_warning = now
                self.get_logger().warning(
                    f"/joint_ctrl cmd_type={msg.cmd_type} ignored "
                    f"(only CMD_TYPE_SERIAL={CMD_TYPE_SERIAL} is simulated)")
            self._cmd_rejected += 1
            return
        mc = msg.motor_cmd
        if len(mc) != N_JOINTS:
            self._cmd_rejected += 1
            return
        q = [float(c.q) for c in mc]
        dq = [float(c.dq) for c in mc]
        tau = [float(c.tau) for c in mc]
        kp = [float(c.kp) for c in mc]
        kd = [float(c.kd) for c in mc]
        with self._lock:
            ok = self.sim.apply_low_cmd(q, dq, tau, kp, kd)
        if ok:
            self._cmd_count += 1
        else:
            self._cmd_rejected += 1

    # --------------------------------------------------------------- RPC API

    def _send_rpc_resp(self, uuid, status, body=None, message=""):
        resp = RpcRespMsg()
        resp.uuid = uuid or ""
        header = {"status": int(status)}
        if message:
            header["message"] = str(message)
        resp.header = json.dumps(header)
        resp.body = json.dumps(body if body is not None else {})
        self.rpc_pub.publish(resp)

    def _rpc_cb(self, req):
        try:
            header = json.loads(req.header) if req.header else {}
            api_id = header.get("api_id")
            if api_id is None:
                self._send_rpc_resp(req.uuid, 1, message="missing api_id in header")
                return
            api_id = int(api_id)
            body = json.loads(req.body) if req.body else {}
            if not isinstance(body, dict):
                body = {}
        except (ValueError, TypeError) as exc:
            self._send_rpc_resp(req.uuid, 1, message=f"bad RPC request: {exc}")
            return

        if api_id == API_CHANGE_MODE:
            mode = body.get("mode")
            with self._lock:
                ok, msg = self.sim.change_mode(mode)
            if ok:
                self._send_rpc_resp(req.uuid, 0, {})
            else:
                self._send_rpc_resp(req.uuid, 1, message=msg)
            return

        if api_id == API_GET_MODE:
            with self._lock:
                mode = int(self.sim.mode)
            self._send_rpc_resp(req.uuid, 0, {"mode": mode})
            return

        if api_id == API_GET_STATUS:
            with self._lock:
                status = self.sim.get_status()
            self._send_rpc_resp(req.uuid, 0, status)
            return

        if api_id == API_GET_ROBOT_INFO:
            self._send_rpc_resp(req.uuid, 0, {
                "robot_type": "K1",
                "robot_name": "Booster K1 (MuJoCo sim)",
                "sim": True,
            })
            return

        if api_id == API_GET_UP:
            self._send_rpc_resp(req.uuid, 1,
                                message="GetUp not implemented in sim bridge")
            return

        self._send_rpc_resp(req.uuid, 1, message=f"unknown api_id {api_id}")

    # ------------------------------------------------------------ /sim/reset

    def _reset_cb(self, request, response):
        with self._lock:
            self.sim.reset()
            self._latest = self.sim.snapshot()
            self._snap_seq += 1
        self._fall_pub_state = None
        response.success = True
        response.message = "sim reset: prepare pose, mode=kDamping"
        return response

    def _push_cb(self, request, response):
        """Sim-only disturbance (fall-detection test): short trunk push."""
        with self._lock:
            self.sim.apply_push(float(self.args.push_force), 0.0,
                                duration_s=float(self.args.push_duration))
        response.success = True
        response.message = (f"push {self.args.push_force:g} N for "
                            f"{self.args.push_duration:g} s")
        return response

    # ----------------------------------------------------------------- logging

    def _log_tick(self):
        now_mono = time.monotonic()
        with self._lock:
            snap = self._latest
            cmd_count = self._cmd_count
            rejected = self._cmd_rejected
        dt_mono = (now_mono - self._last_log_mono) if self._last_log_mono is not None else 0.0
        steps = self._phys_steps - self._last_log_steps
        max_gap = self._phys_max_gap_s
        self._last_log_mono = now_mono
        self._last_log_steps = self._phys_steps
        self._phys_max_gap_s = 0.0
        self.get_logger().info(
            f"t={snap.time_s:6.2f}s mode={MODE_NAMES.get(snap.mode, snap.mode)} "
            f"bc={snap.body_control} fall={snap.fall_down_state} "
            f"rpy=({snap.rpy[0]:+.2f},{snap.rpy[1]:+.2f},{snap.rpy[2]:+.2f}) "
            f"z={snap.root_pos[2]:.3f} stand={'on' if snap.stand_active else 'off'} "
            f"low_pub={self._low_pub_count} cmd={cmd_count} rej={rejected} "
            f"dt={dt_mono:.2f}s steps={steps} max_gap={max_gap * 1000:.0f}ms")


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="Booster K1 MuJoCo sim-firmware ROS 2 node")
    ap.add_argument("--model", default=DEFAULT_MODEL, help="MJCF path")
    ap.add_argument("--policy-json", default=DEFAULT_POLICY_JSON,
                    help="policy.json providing prepare_state pose/gains")
    ap.add_argument("--stand", action=argparse.BooleanOptionalAction, default=True,
                    help="virtual test stand (weld trunk while Prepare/interp; "
                         "released when the policy takes over). --no-stand lets "
                         "the robot fall for fall detection tests")
    ap.add_argument("--low-state-hz", type=float, default=100.0,
                    help="publish rate of /low_state (default 100 Hz)")
    ap.add_argument("--push-force", type=float, default=100.0,
                    help="force (N) applied on the trunk by /sim/push (default 100)")
    ap.add_argument("--push-duration", type=float, default=0.25,
                    help="push duration in s for /sim/push (default 0.25)")
    return ap.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    rclpy.init()
    node = SimBoardNode(args)
    node.start()
    executor = MultiThreadedExecutor(num_threads=2)
    executor.add_node(node)
    try:
        executor.spin()
    except KeyboardInterrupt:
        pass
    finally:
        node.stop()
        try:
            executor.shutdown()
        except Exception:
            pass
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()

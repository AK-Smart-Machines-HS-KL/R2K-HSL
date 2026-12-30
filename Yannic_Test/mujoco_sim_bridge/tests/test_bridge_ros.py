#!/usr/bin/env python3
"""ROS 2 protocol smoke test for a running `sim_board_node.py`.

Requires the built msg overlay workspace sourced:
  source /opt/ros/humble/setup.bash
  source ros2_ws/install/setup.bash

Start the bridge in another terminal, then:
  python3 tests/test_bridge_ros.py
"""
import json
import sys
import threading
import time
import uuid as uuid_mod

import rclpy
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy

from booster_interface.msg import (FallDownState, LowCmd, LowState, MotorCmd,
                                   Odometer)
from booster_msgs.msg import RpcReqMsg, RpcRespMsg
from std_srvs.srv import Trigger

PREPARE_Q = [0.0, 0.0, 0.0, -1.4, 0.0, -0.4, 0.0, 1.4, 0.0, 0.4,
             -0.4, 0.0, 0.0, 0.8, -0.4, 0.0,
             -0.4, 0.0, 0.0, 0.8, -0.4, 0.0]
PREPARE_KP = [4.0, 4.0] + [10.0] * 8 + [80.0] * 4 + [50.0, 50.0] \
             + [80.0] * 4 + [50.0, 50.0]
PREPARE_KD = [0.25, 0.25] + [1.0] * 8 + [4.0] * 4 + [2.0, 2.0] \
             + [4.0] * 4 + [2.0, 2.0]


class BridgeTestClient(Node):
    def __init__(self):
        super().__init__("sim_bridge_test_client")
        low_qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        joint_qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                               durability=DurabilityPolicy.VOLATILE)
        self.low_msgs = []
        self.low_times = []
        self.low_count = 0
        self.fall_msgs = []
        self.odom_msgs = []
        self.responses = {}
        self._resp_lock = threading.Lock()
        self._resp_events = {}

        self.create_subscription(LowState, "/low_state", self._low_cb, low_qos)
        self.create_subscription(FallDownState, "/fall_down", self._fall_cb, low_qos)
        self.create_subscription(Odometer, "/odometer_state", self._odom_cb, 10)
        self.create_subscription(RpcRespMsg, "/LocoApiTopicResp", self._resp_cb, 10)
        self.cmd_pub = self.create_publisher(LowCmd, "/joint_ctrl", joint_qos)
        self.rpc_pub = self.create_publisher(RpcReqMsg, "/LocoApiTopicReq", 10)
        self.reset_cli = self.create_client(Trigger, "/sim/reset")

    def _low_cb(self, msg):
        self.low_count += 1
        self.low_msgs.append(msg)
        self.low_times.append(time.monotonic())
        if len(self.low_msgs) > 20:
            self.low_msgs.pop(0)
            self.low_times.pop(0)

    def _fall_cb(self, msg):
        self.fall_msgs.append(msg)

    def _odom_cb(self, msg):
        self.odom_msgs.append(msg)

    def _resp_cb(self, msg):
        with self._resp_lock:
            self.responses[msg.uuid] = msg
            ev = self._resp_events.get(msg.uuid)
        if ev is not None:
            ev.set()

    def rpc(self, api_id, body=None, timeout=2.0):
        req = RpcReqMsg()
        uid = f"test_{uuid_mod.uuid4().hex[:12]}"
        req.uuid = uid
        req.header = json.dumps({"api_id": int(api_id)})
        req.body = json.dumps(body if body is not None else {})
        ev = threading.Event()
        with self._resp_lock:
            self._resp_events[uid] = ev
        self.rpc_pub.publish(req)
        if not ev.wait(timeout):
            return None, None
        with self._resp_lock:
            resp = self.responses.pop(uid, None)
            self._resp_events.pop(uid, None)
        if resp is None:
            return None, None
        return json.loads(resp.header or "{}"), json.loads(resp.body or "{}")

    def publish_low_cmd(self, q, kp, kd, tau=None):
        msg = LowCmd()
        msg.cmd_type = 1  # CMD_TYPE_SERIAL
        tau = tau if tau is not None else [0.0] * 22
        for i in range(22):
            mc = MotorCmd()
            mc.mode = 0
            mc.q = float(q[i])
            mc.dq = 0.0
            mc.tau = float(tau[i])
            mc.kp = float(kp[i])
            mc.kd = float(kd[i])
            mc.weight = 0.0
            msg.motor_cmd.append(mc)
        self.cmd_pub.publish(msg)


def wait_until(cond, timeout, label):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if cond():
            return
        time.sleep(0.02)
    raise AssertionError(f"timeout waiting for {label}")


def main():
    rclpy.init()
    cli = BridgeTestClient()
    exe = MultiThreadedExecutor(num_threads=2)
    exe.add_node(cli)
    spin_thread = threading.Thread(target=exe.spin, daemon=True)
    spin_thread.start()
    try:
        # --- discovery / low_state + fall_down ---
        wait_until(lambda: len(cli.low_msgs) > 3, 5.0, "/low_state messages")
        wait_until(lambda: len(cli.fall_msgs) > 0, 3.0, "/fall_down message")
        wait_until(lambda: len(cli.odom_msgs) > 0, 3.0, "/odometer_state message")
        time.sleep(1.0)
        n0 = cli.low_count
        t0 = time.monotonic()
        time.sleep(1.0)
        n1 = cli.low_count
        rate = (n1 - n0) / max(time.monotonic() - t0, 1e-6)
        assert 50.0 <= rate <= 150.0, f"unexpected /low_state rate {rate:.1f} Hz"

        low = cli.low_msgs[-1]
        assert len(low.motor_state_parallel) == 22
        assert len(low.motor_state_serial) == 22
        for i in (0, 13, 21):
            a, b = low.motor_state_serial[i], low.motor_state_parallel[i]
            assert abs(a.q - PREPARE_Q[i]) < 0.05, (i, a.q, PREPARE_Q[i])
            assert abs(a.q - b.q) < 1e-6 and abs(a.dq - b.dq) < 1e-6
            assert a.temperature == 30 and b.temperature == 30
        assert abs(low.imu_state.rpy[0]) < 0.1 and abs(low.imu_state.rpy[1]) < 0.1, \
            list(low.imu_state.rpy)
        assert abs(low.imu_state.acc[2] - 9.81) < 0.5, list(low.imu_state.acc)
        assert cli.fall_msgs[-1].fall_down_state == 0
        print(f"PASS discovery: low_state {rate:.1f} Hz, fall=0, odom samples={len(cli.odom_msgs)}")

        # --- RPC GetStatus / GetMode ---
        hdr, body = cli.rpc(2018, {})
        assert hdr and hdr.get("status") == 0, hdr
        assert body == {"current_mode": 0, "current_body_control": 1,
                        "current_actions": []}, body
        hdr, body = cli.rpc(2017, {})
        assert hdr and hdr.get("status") == 0 and body == {"mode": 0}, (hdr, body)
        print("PASS RPC GetStatus/GetMode (Damping)")

        # --- Damping -> Custom refused ---
        hdr, body = cli.rpc(2000, {"mode": 3})
        assert hdr and hdr.get("status") != 0, (hdr, body)
        hdr, body = cli.rpc(2018, {})
        assert body["current_mode"] == 0
        print("PASS ChangeMode(kCustom) refused from kDamping")

        # --- Prepare accepted ---
        hdr, body = cli.rpc(2000, {"mode": 1})
        assert hdr and hdr.get("status") == 0, (hdr, body)
        wait_until(lambda: cli.rpc(2018, {})[1]["current_mode"] == 1, 1.0, "mode Prepare")
        hdr, body = cli.rpc(2018, {})
        assert body["current_body_control"] == 2, body
        # prime LowCmd at 50 Hz for 0.4 s, like the board during PREPARING
        for _ in range(20):
            cli.publish_low_cmd(PREPARE_Q, PREPARE_KP, PREPARE_KD)
            time.sleep(0.02)
        low = cli.low_msgs[-1]
        assert abs(low.imu_state.rpy[0]) < 0.1 and abs(low.imu_state.rpy[1]) < 0.1
        print("PASS Prepare: body_control=2, upright")

        # --- Custom accepted, 1 s interpolation holding prepare targets ---
        hdr, body = cli.rpc(2000, {"mode": 3})
        assert hdr and hdr.get("status") == 0, (hdr, body)
        wait_until(lambda: cli.rpc(2018, {})[1]["current_mode"] == 3, 1.0, "mode Custom")
        for _ in range(50):
            cli.publish_low_cmd(PREPARE_Q, PREPARE_KP, PREPARE_KD)
            time.sleep(0.02)
        low = cli.low_msgs[-1]
        rpy = list(low.imu_state.rpy)
        assert abs(rpy[0]) < 0.15 and abs(rpy[1]) < 0.15, rpy
        assert abs(low.motor_state_serial[13].q - 0.8) < 0.15, low.motor_state_serial[13].q
        print(f"PASS Custom interp 1 s on stand: rpy=({rpy[0]:+.3f},{rpy[1]:+.3f})")

        # --- Damping accepted from Custom, returns upright on stand ---
        hdr, body = cli.rpc(2000, {"mode": 0})
        assert hdr and hdr.get("status") == 0, (hdr, body)
        hdr, body = cli.rpc(2018, {})
        assert body["current_mode"] == 0 and body["current_body_control"] == 1, body
        time.sleep(0.3)
        assert cli.fall_msgs[-1].fall_down_state == 0
        print("PASS ChangeMode(kDamping) accepted")

        # --- unknown API + reset service ---
        hdr, body = cli.rpc(99999, {})
        assert hdr and hdr.get("status") != 0, hdr
        assert cli.reset_cli.wait_for_service(timeout_sec=2.0)
        fut = cli.reset_cli.call_async(Trigger.Request())
        wait_until(fut.done, 2.0, "/sim/reset")
        resp = fut.result()
        assert resp.success, resp.message
        hdr, body = cli.rpc(2018, {})
        assert body["current_mode"] == 0, body
        print("PASS unknown RPC rejected + /sim/reset")

        print("ALL ROS BRIDGE TESTS PASSED")
    finally:
        exe.shutdown()
        cli.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    try:
        main()
    except AssertionError as e:
        print(f"FAIL: {e}")
        sys.exit(1)

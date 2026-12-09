#!/usr/bin/env python3
"""K1 Motion Board GATE 0 RPC probe (ChangeMode round-trip).

Runs ON the K1 (ssh k1). Sequence: environment capture (low_state/fall_down) ->
read-only RPC queries (GetRobotInfo, GetMode, GetStatus) -> ChangeMode kPrepare ->
verify mode + observe posture -> ChangeMode kDamping (script ALWAYS ends in damping).

Answers the GATE 0 motion questions from utils/motion_board/docs/k1_lowlevel_facts.md:
  1. Does ChangeMode(2000, {"mode": 1}) transition succeed from the current state?
  2. Does GetMode/GetStatus reflect the transition immediately?
  3. Does ChangeMode(2000, {"mode": 0}) reliably return to damping?
  4. What does low_state report in each mode (pitch, motor modes)?

Usage (ON the K1):
  source /opt/booster/BoosterRos2Interface/install/setup.bash
  python3 probe_rpc.py --stand-secured
"""
import sys
import json
import time
import argparse
import threading

try:
    import rclpy
    from rclpy.node import Node
    from booster_msgs.msg import RpcReqMsg, RpcRespMsg
    from booster_interface.msg import LowState, FallDownState
except ImportError as e:
    print(f"FATAL: ROS 2 / booster msgs not sourced. Run on the K1 after sourcing "
          f"/opt/booster/BoosterRos2Interface/install/setup.bash\n{e}")
    sys.exit(1)

API_CHANGE_MODE = 2000
API_GET_MODE = 2017
API_GET_STATUS = 2018
API_GET_ROBOT_INFO = 2022

MODE_DAMPING = 0
MODE_PREPARE = 1
MODE_CUSTOM = 3

RESP_TIMEOUT_S = 3.0
TELEMETRY_WARMUP_S = 1.5
PREPARE_OBSERVE_S = 6.0
OBSERVE_TICK_S = 2.0

MODE_NAMES = {-1: "kUnknown", 0: "kDamping", 1: "kPrepare", 2: "kWalking", 3: "kCustom", 4: "kSoccer"}


class RpcProbe(Node):
    def __init__(self):
        super().__init__('motion_board_rpc_probe')
        self.pub = self.create_publisher(RpcReqMsg, '/LocoApiTopicReq', 10)
        self.sub = self.create_subscription(RpcRespMsg, '/LocoApiTopicResp', self._resp_cb, 10)
        self.low_sub = self.create_subscription(LowState, '/low_state', self._low_cb, 10)
        self.fall_sub = self.create_subscription(FallDownState, '/fall_down', self._fall_cb, 10)
        self._lock = threading.Lock()
        self._resp = None
        self._resp_ev = threading.Event()
        self.low_msg = None
        self.fall_msg = None

    def _resp_cb(self, msg):
        with self._lock:
            self._resp = msg
        self._resp_ev.set()

    def _low_cb(self, msg):
        self.low_msg = msg

    def _fall_cb(self, msg):
        self.fall_msg = msg

    def send(self, api_id, body_dict, label):
        self._resp_ev.clear()
        with self._lock:
            self._resp = None
        rpc = RpcReqMsg()
        rpc.uuid = f"mb_probe_{int(time.time() * 1000)}"
        rpc.header = json.dumps({"api_id": api_id})
        rpc.body = json.dumps(body_dict)
        sent_uuid = rpc.uuid
        self.pub.publish(rpc)

        deadline = time.time() + RESP_TIMEOUT_S
        matched = None
        while time.time() < deadline and matched is None:
            self._resp_ev.wait(timeout=deadline - time.time())
            with self._lock:
                resp = self._resp
            if resp is not None:
                resp_uuid = getattr(resp, 'uuid', None)
                if resp_uuid in (None, sent_uuid, ''):
                    matched = resp
        if matched is None:
            print(f"  [{label}] api={api_id} body={body_dict} -> NO RESPONSE (timeout {RESP_TIMEOUT_S}s)", flush=True)
        else:
            header_raw = getattr(matched, 'header', '')
            body_raw = getattr(matched, 'body', '')
            header_str = header_raw
            try:
                header_str = json.dumps(json.loads(header_raw))
            except (ValueError, TypeError):
                pass
            print(f"  [{label}] api={api_id} body={body_dict} -> header={header_str} body={body_raw}", flush=True)
        return matched

    def state_line(self, tag):
        m = self.low_msg
        f = self.fall_msg
        if m is None or len(m.motor_state_parallel) == 0:
            print(f"  {tag}: low_state not received yet", flush=True)
            return
        pitch = m.imu_state.rpy[1]
        temps = [s.temperature for s in m.motor_state_parallel]
        modes = sorted({s.mode for s in m.motor_state_parallel})
        fall = f.fall_down_state if f is not None else '?'
        print(f"  {tag}: pitch={pitch:+.3f} rad  motor_modes={modes}  "
              f"temp={min(temps)}..{max(temps)} C  fall={fall}", flush=True)

    def query_mode(self, label):
        resp = self.send(API_GET_MODE, {}, label)
        if resp is not None:
            try:
                body = json.loads(getattr(resp, 'body', '{}') or '{}')
                mode = body.get("mode", "?")
                print(f"    -> reported mode={mode} ({MODE_NAMES.get(mode, '?')})", flush=True)
                return mode
            except (ValueError, AttributeError) as e:
                print(f"    -> could not parse GetMode body: {e}", flush=True)
        return None

    def force_damping(self):
        print("  [SAFETY] forcing kDamping", flush=True)
        self.send(API_CHANGE_MODE, {"mode": MODE_DAMPING}, "ChangeMode->kDamping")
        time.sleep(1.0)
        self.query_mode("GetMode-after-damping")


def main():
    parser = argparse.ArgumentParser(description='K1 Motion Board GATE 0 RPC probe')
    parser.add_argument('--stand-secured', action='store_true',
                        help='Acknowledge the K1 is secured on a stand')
    args, ros_args = parser.parse_known_args()

    if not args.stand_secured:
        print("=" * 60, flush=True)
        print("SAFETY GATE: the K1 MUST be secured on a stand.", flush=True)
        print("This probe commands ChangeMode kPrepare (posture transition).", flush=True)
        print("Re-run with --stand-secured once the robot is strapped down.", flush=True)
        print("=" * 60, flush=True)
        sys.exit(1)

    sys.argv = [sys.argv[0]] + ros_args
    rclpy.init()
    node = RpcProbe()
    spin_thread = threading.Thread(target=rclpy.spin, args=(node,), daemon=True)
    spin_thread.start()

    print("=" * 70, flush=True)
    print("K1 MOTION BOARD GATE 0 RPC PROBE", flush=True)
    print("=" * 70, flush=True)

    time.sleep(TELEMETRY_WARMUP_S)
    print(">>> STEP 0: environment before probe", flush=True)
    node.state_line("pre-state")
    print(flush=True)

    try:
        print(">>> STEP 1: read-only RPC queries", flush=True)
        resp = node.send(API_GET_ROBOT_INFO, {}, "GetRobotInfo")
        if resp is not None:
            try:
                body = json.loads(getattr(resp, 'body', '{}') or '{}')
                print(f"    name={body.get('name', '?')} model={body.get('model', '?')} "
                      f"version={body.get('version', '?')} nickname={body.get('nickname', '?')}", flush=True)
            except ValueError as e:
                print(f"    parse error: {e}", flush=True)
        node.query_mode("GetMode-initial")
        node.send(API_GET_STATUS, {}, "GetStatus")
        print(flush=True)
        time.sleep(1.0)

        print(">>> STEP 2: ChangeMode kPrepare (POSTURE TRANSITION — watch robot)", flush=True)
        node.send(API_CHANGE_MODE, {"mode": MODE_PREPARE}, "ChangeMode->kPrepare")
        time.sleep(1.0)
        node.query_mode("GetMode-after-prepare")
        t0 = time.time()
        while time.time() - t0 < PREPARE_OBSERVE_S:
            node.state_line(f"prepare+{time.time() - t0:4.1f}s")
            time.sleep(OBSERVE_TICK_S)
        print(flush=True)

        print(">>> STEP 3: ChangeMode kDamping (teardown)", flush=True)
        node.send(API_CHANGE_MODE, {"mode": MODE_DAMPING}, "ChangeMode->kDamping")
        time.sleep(1.0)
        node.query_mode("GetMode-after-damping")
        node.state_line("post-damping")
        print(flush=True)

        print("=" * 70, flush=True)
        print("PROBE COMPLETE — copy output into SESSION_CHANGELOG.md", flush=True)
        print("Note: mode 3 (kCustom) NOT probed (needs /joint_ctrl publisher, board bring-up day)", flush=True)
        print("=" * 70, flush=True)
    finally:
        node.force_damping()
        rclpy.shutdown()
        spin_thread.join(timeout=3.0)
        node.destroy_node()


if __name__ == '__main__':
    main()

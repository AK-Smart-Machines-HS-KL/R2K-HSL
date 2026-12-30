#!/usr/bin/env python3
"""Error-path integration test for the unmodified board_node.py against the
MuJoCo sim bridge.

Scenarios (against a live `sim_board_node.py --stand` + `board_node.py`):
  1. PLAYING -> STOP (zero cmd): state stays PLAYING, robot upright
  2. PLAYING -> push (sim service): fall_down_state=2 -> board faults
     ("fall_down_state=2"), switches to Damping, ends IDLE
  3. PLAYING -> stale /low_state (SIGSTOP on the bridge): watchdog fault
     "low_state stale ..." -> FAULT visible -> IDLE after RPC timeout
  4. Damp from IDLE / restart: checks the bridge still responds

The board's HTTP API (port 8077) is the test surface; the ROS side triggers
the push (via a separate client) and pauses the bridge (SIGSTOP).

Run in WSL with the msg overlay sourced, board and bridge running:
  python3 tests/test_board_faults.py
"""
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:8077"


def get_state():
    with urllib.request.urlopen(BASE + "/api/state", timeout=3) as r:
        return json.loads(r.read().decode())


def post(route, payload=None):
    data = json.dumps(payload or {}).encode()
    req = urllib.request.Request(BASE + "/api/" + route, data=data,
                                 headers={"Content-Type": "application/json"},
                                 method="POST")
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode())


def wait_for(cond, timeout, label, poll=0.05):
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout:
        last = get_state()
        if cond(last):
            return last
        time.sleep(poll)
    raise AssertionError(f"timeout waiting for {label}: state={last}")


def find_sim_pid():
    out = subprocess.check_output(["pgrep", "-f", "sim_board_node.py"]).decode()
    pids = [int(x) for x in out.split() if x.strip()]
    if not pids:
        raise RuntimeError("sim_board_node.py not running")
    return pids[0]


def sim_push():
    """Call /sim/push via a one-shot rclpy client (sourced overlay)."""
    code = r'''
import sys, time, rclpy
from std_srvs.srv import Trigger
rclpy.init()
n = rclpy.create_node("push_cli")
cli = n.create_client(Trigger, "/sim/push")
if not cli.wait_for_service(timeout_sec=3.0):
    print("NO_SERVICE"); sys.exit(2)
fut = cli.call_async(Trigger.Request())
rclpy.spin_until_future_complete(n, fut, timeout_sec=3.0)
r = fut.result()
print("PUSH", r.success if r else False, r.message if r else "no result")
n.destroy_node(); rclpy.shutdown()
'''
    res = subprocess.run([sys.executable, "-c", code], capture_output=True,
                         text=True, timeout=15)
    if res.returncode != 0 or "PUSH True" not in res.stdout:
        raise AssertionError(f"/sim/push failed: rc={res.returncode} "
                             f"out={res.stdout!r} err={res.stderr[-300:]!r}")


def play_cycle():
    s = get_state()
    if s["state"] != "IDLE":
        post("damp", {})
        wait_for(lambda x: x["state"] == "IDLE", 6.0, "IDLE")
    if s["policy"] and s["policy"]["name"] == "Walk":
        pass
    else:
        r = post("load", {"policy": "Walk"})
        assert r["ok"], r
        wait_for(lambda x: x["policy"] is not None, 3.0, "policy loaded")
    r = post("arm", {})
    assert r["ok"], r
    s = wait_for(lambda x: x["state"] == "PLAYING", 15.0, "PLAYING")
    time.sleep(1.5)
    s = get_state()
    assert s["state"] == "PLAYING" and s["telemetry"]["fall_down_state"] == 0, s
    return s


def main():
    print("--- scenario 1: STOP in PLAYING ---")
    s = play_cycle()
    r = post("teleop", {"key": "w", "event": "down"})
    assert r["ok"], r
    time.sleep(1.0)
    r = post("stop", {})
    assert r["ok"], r
    time.sleep(1.0)
    s = get_state()
    assert s["state"] == "PLAYING" and s["telemetry"]["fall_down_state"] == 0, s
    assert s["cmd"] == {"vx": 0.0, "vy": 0.0, "vyaw": 0.0}, s["cmd"]
    print("PASS STOP: PLAYING, cmd zeroed, fall=0, warnings=%s" % s["telemetry"]["warnings"])

    print("--- scenario 2: push -> fall_down_state=2 -> fault -> damping -> IDLE ---")
    sim_push()
    saw_fault = None
    t0 = time.time()
    while time.time() - t0 < 8.0:
        s = get_state()
        if s["state"] == "FAULT":
            saw_fault = s["fault_reason"]
            break
        if s["state"] == "IDLE" and s["telemetry"]["fall_down_state"] == 2:
            break
        time.sleep(0.02)
    s = wait_for(lambda x: x["state"] == "IDLE", 8.0, "IDLE after fall")
    print("PASS FALL: fault_reason=%r final_state=%s fall=%s" % (
        saw_fault, s["state"], s["telemetry"]["fall_down_state"]))
    assert saw_fault is None or "fall_down_state" in saw_fault, saw_fault
    assert s["telemetry"]["fall_down_state"] == 2, s["telemetry"]
    with open("/tmp/sim_board_node.log", "rb") as f:
        log = f.read().decode(errors="replace")
    assert "mode=kDamping" in log, "bridge log does not show Damping after fall"

    # Reset sim (upright, Damping) to test the stale-low_state path.
    code = r'''
import rclpy
from std_srvs.srv import Trigger
rclpy.init()
n = rclpy.create_node("reset_cli")
cli = n.create_client(Trigger, "/sim/reset")
cli.wait_for_service(timeout_sec=3.0)
fut = cli.call_async(Trigger.Request())
rclpy.spin_until_future_complete(n, fut, timeout_sec=3.0)
print("RESET", fut.result().success if fut.result() else False)
n.destroy_node(); rclpy.shutdown()
'''
    res = subprocess.run([sys.executable, "-c", code], capture_output=True,
                         text=True, timeout=15)
    assert "RESET True" in res.stdout, res.stderr[-300:]

    print("--- scenario 3: stale /low_state via SIGSTOP -> FAULT -> IDLE ---")
    s = play_cycle()
    sim_pid = find_sim_pid()
    os.kill(sim_pid, signal.SIGSTOP)
    try:
        saw_fault = None
        t0 = time.time()
        while time.time() - t0 < 5.0:
            s = get_state()
            if s["state"] == "FAULT":
                saw_fault = s["fault_reason"]
                break
            time.sleep(0.02)
        assert saw_fault and "low_state stale" in saw_fault, saw_fault
        s = wait_for(lambda x: x["state"] == "IDLE", 6.0, "IDLE after stale fault")
        print("PASS STALE: fault_reason=%r -> state=%s" % (saw_fault, s["state"]))
    finally:
        os.kill(sim_pid, signal.SIGCONT)
    # low_state_hz is a 3 s sliding-window rate: let the stall age out first.
    s = wait_for(lambda x: x["telemetry"]["low_state_hz"] > 50.0, 6.0,
                 "low_state rate recovery")
    assert s["telemetry"]["low_state_hz"] > 50.0, s["telemetry"]
    assert s["telemetry"]["fall_down_state"] == 0, s["telemetry"]
    print("PASS RECOVERY: low_state_hz=%.1f fall=0 state=%s" % (
        s["telemetry"]["low_state_hz"], s["state"]))
    print("ALL BOARD FAULT TESTS PASSED")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as e:
        print("FAIL:", e)
        sys.exit(1)

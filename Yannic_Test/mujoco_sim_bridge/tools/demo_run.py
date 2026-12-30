#!/usr/bin/env python3
"""End-to-end demo run against the unmodified motion board + MuJoCo sim bridge.

Drives the board's HTTP API (port 8077) and calls the bridge's `/sim/reset`
service (rclpy) between attempts:

    LOAD Walk -> ARM -> PLAYING -> stand (default 10 s)
              -> teleop `w` (default 3 s) -> stop -> DAMP -> IDLE

Telemetry is sampled at `--sample-hz` into `logs/demo_<ts>.jsonl`; a summary
is written to `logs/demo_<ts>.json` (phase metrics, command ramps, clock
jumps, board run id -> `logs/policy_trace_<run_id>.jsonl`).

WSL clock-jump guard: systemd-timesyncd in WSL can step the wall clock back
~2 s every ~32 s (host clock unsynced). The guard records every backward
`time.time()` step; if a trial loses PLAYING (e.g. board fault while its
wall-clock timer is stalled) it recovers and retries (up to --max-attempts).

Run in WSL with the msg overlay sourced and sim bridge + board running:
  python3 tools/demo_run.py
"""
import argparse
import datetime
import json
import os
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_LOG_DIR = os.path.join(os.path.dirname(HERE), "logs")


# --------------------------------------------------------------------------
# HTTP helpers (board API)
# --------------------------------------------------------------------------

def get_state(base, timeout=3.0):
    with urllib.request.urlopen(base + "/api/state", timeout=timeout) as r:
        return json.loads(r.read().decode())


def post(base, route, payload=None, timeout=5.0):
    data = json.dumps(payload or {}).encode()
    req = urllib.request.Request(base + "/api/" + route, data=data,
                                 headers={"Content-Type": "application/json"},
                                 method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def wait_for(base, cond, timeout, label, poll=0.03):
    t0 = time.monotonic()
    last = None
    while time.monotonic() - t0 < timeout:
        try:
            last = get_state(base)
        except Exception as exc:  # noqa: BLE001 - keep polling on transient HTTP errors
            last = {"_error": str(exc)}
        if isinstance(last, dict) and "_error" not in last and cond(last):
            return last
        time.sleep(poll)
    raise TimeoutError(f"timeout waiting for {label}: {last}")


# --------------------------------------------------------------------------
# /sim/reset via rclpy (optional; degrades to a warning when ROS is absent)
# --------------------------------------------------------------------------

class SimResetClient:
    def __init__(self):
        self.node = None
        self.cli = None
        self.error = None
        try:
            import rclpy
            from std_srvs.srv import Trigger
            rclpy.init(args=None)
            self.node = rclpy.create_node("demo_run_reset_cli")
            self.cli = self.node.create_client(Trigger, "/sim/reset")
            self._rclpy = rclpy
        except Exception as exc:  # noqa: BLE001
            self.error = f"rclpy unavailable: {exc}"
            self.node = None

    def reset(self, timeout=3.0):
        if self.node is None:
            return False, self.error or "no rclpy"
        if not self.cli.wait_for_service(timeout_sec=timeout):
            return False, "/sim/reset service not available"
        from std_srvs.srv import Trigger
        fut = self.cli.call_async(Trigger.Request())
        self._rclpy.spin_until_future_complete(self.node, fut, timeout_sec=timeout)
        res = fut.result()
        if res is None:
            return False, "no response from /sim/reset"
        return bool(res.success), res.message

    def close(self):
        if self.node is not None:
            try:
                self.node.destroy_node()
                self._rclpy.shutdown()
            except Exception:  # noqa: BLE001
                pass


# --------------------------------------------------------------------------
# Clock-jump guard
# --------------------------------------------------------------------------

class ClockGuard:
    """Watches time.time() for backward steps (NTP/timesyncd steps)."""

    def __init__(self, period=0.02, threshold=0.25):
        self.period = period
        self.threshold = threshold
        self.jumps = []
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        prev_r = time.time()
        while not self._stop.is_set():
            time.sleep(self.period)
            r = time.time()
            dr = r - prev_r
            if dr < -self.threshold:
                self.jumps.append({"t_mono": round(time.monotonic(), 3),
                                   "realtime_gap_s": round(dr, 3)})
            prev_r = r

    def jumps_since(self, t_mono):
        return [j for j in self.jumps if j["t_mono"] >= t_mono]

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)


# --------------------------------------------------------------------------
# Trial
# --------------------------------------------------------------------------

class Sampler:
    """Polls /api/state at a fixed rate and appends records to the JSONL file."""

    def __init__(self, base, fh, sample_hz, phase="setup"):
        self.base = base
        self.fh = fh
        self.period = 1.0 / max(sample_hz, 1.0)
        self.phase = phase
        self.attempt = 0
        self.t0 = time.monotonic()
        self.prev_poll = None
        self.max_gap_s = 0.0
        self.records = []
        self._stop = threading.Event()
        self._thread = None
        self._lock = threading.Lock()

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def set_phase(self, phase):
        with self._lock:
            self.phase = phase

    def _run(self):
        while not self._stop.is_set():
            tick = time.monotonic()
            try:
                s = get_state(self.base)
            except Exception as exc:  # noqa: BLE001
                rec = {"t": round(tick - self.t0, 3), "phase": self.phase,
                       "error": str(exc)}
            else:
                t = s.get("telemetry") or {}
                now = time.monotonic()
                if self.prev_poll is not None:
                    gap = now - self.prev_poll
                    if gap > self.max_gap_s:
                        self.max_gap_s = gap
                self.prev_poll = now
                with self._lock:
                    phase = self.phase
                    attempt = self.attempt
                rec = {
                    "t": round(now - self.t0, 3),
                    "attempt": attempt,
                    "phase": phase,
                    "state": s.get("state"),
                    "arm_phase": s.get("arm_phase"),
                    "fault": s.get("fault_reason"),
                    "cmd": s.get("cmd"),
                    "loop_hz": t.get("loop_hz"),
                    "low_state_hz": t.get("low_state_hz"),
                    "fall_down_state": t.get("fall_down_state"),
                    "roll": t.get("roll"),
                    "pitch": t.get("pitch"),
                    "temp_max": t.get("temp_max"),
                    "warnings": t.get("warnings"),
                    "run_id": (s.get("run") or {}).get("id"),
                }
            self.records.append(rec)
            self.fh.write(json.dumps(rec) + "\n")
            self.fh.flush()
            delay = self.period - (time.monotonic() - tick)
            if delay > 0:
                time.sleep(delay)

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.5)


def summarize_phase(records, phase, attempt):
    rs = [r for r in records
          if r.get("phase") == phase and r.get("attempt") == attempt and "error" not in r]
    if not rs:
        return {"samples": 0}
    rolls = [abs(r["roll"]) for r in rs if r.get("roll") is not None]
    pitches = [abs(r["pitch"]) for r in rs if r.get("pitch") is not None]
    lows = [r["low_state_hz"] for r in rs if r.get("low_state_hz")]
    loops = [r["loop_hz"] for r in rs if r.get("loop_hz")]
    vxs = [(r.get("cmd") or {}).get("vx", 0.0) for r in rs]
    t = [r["t"] for r in rs]

    def stats(xs):
        if not xs:
            return None
        return {"min": round(min(xs), 2), "mean": round(sum(xs) / len(xs), 2),
                "max": round(max(xs), 2)}

    return {
        "samples": len(rs),
        "duration_s": round(t[-1] - t[0], 2) if len(t) > 1 else 0.0,
        "max_abs_roll_rad": round(max(rolls), 4) if rolls else None,
        "max_abs_pitch_rad": round(max(pitches), 4) if pitches else None,
        "low_state_hz": stats(lows),
        "loop_hz": stats(loops),
        "cmd_vx_max": round(max(vxs), 3) if vxs else None,
        "states_seen": sorted({r["state"] for r in rs}),
        "faults_seen": sorted({r["fault"] for r in rs if r.get("fault")}),
        "warnings_seen": sorted({w for r in rs for w in (r.get("warnings") or [])}),
    }


def attempt_once(base, args, sampler, attempt):
    """One arm -> stand -> walk -> stop/damp trial. Returns (ok, details)."""
    t_start = time.monotonic()
    details = {"attempt": attempt}

    s = get_state(base)
    if s["state"] != "IDLE":
        post(base, "damp", {})
        s = wait_for(base, lambda x: x["state"] == "IDLE", 6.0, "IDLE")
    if s.get("policy") is None or s["policy"].get("name") != args.policy:
        sampler.set_phase("load")
        r = post(base, "load", {"policy": args.policy})
        if not r.get("ok"):
            raise RuntimeError(f"load failed: {r}")
        s = wait_for(base, lambda x: x.get("policy") is not None, 3.0, "policy loaded")

    # Reset sim to upright prepare pose (also re-engages the virtual stand).
    sampler.set_phase("reset")
    if not args.no_reset:
        ok_reset, msg = args.reset_client.reset()
        details["reset"] = {"ok": ok_reset, "message": msg}
        if not ok_reset:
            raise RuntimeError(f"/sim/reset failed: {msg}")
        time.sleep(0.4)
        wait_for(base, lambda x: (x.get("telemetry") or {}).get("fall_down_state") == 0,
                 3.0, "fall_down_state=0 after reset")

    # ARM -> PLAYING (board: Prepare -> Custom -> 1 s interpolation -> PLAY)
    sampler.set_phase("arm")
    t_arm = time.monotonic()
    r = post(base, "arm", {})
    if not r.get("ok"):
        raise RuntimeError(f"arm failed: {r}")
    s = wait_for(base, lambda x: x["state"] == "PLAYING", args.play_timeout, "PLAYING")
    details["arm_to_playing_s"] = round(time.monotonic() - t_arm, 2)
    run_id = (s.get("run") or {}).get("id")
    details["run_id"] = run_id

    # Stand phase
    sampler.set_phase("stand")
    t_stand = time.monotonic()
    while time.monotonic() - t_stand < args.stand_seconds:
        s = get_state(base)
        if s["state"] != "PLAYING":
            break
        time.sleep(0.03)
    details["stand_s"] = round(time.monotonic() - t_stand, 2)
    if s["state"] != "PLAYING":
        details["failed_in"] = "stand"
        details["fault"] = s.get("fault_reason")
        return False, details

    # Walk phase: hold `w` for walk_seconds, then release (ramps decel).
    sampler.set_phase("walk")
    r = post(base, "teleop", {"key": "w", "event": "down"})
    if not r.get("ok"):
        details["failed_in"] = "teleop down"
        details["fault"] = r.get("message")
        return False, details
    t_walk = time.monotonic()
    while time.monotonic() - t_walk < args.walk_seconds:
        s = get_state(base)
        if s["state"] != "PLAYING":
            break
        time.sleep(0.03)
    details["walk_s"] = round(time.monotonic() - t_walk, 2)
    post(base, "teleop", {"key": "w", "event": "up"})
    if s["state"] != "PLAYING":
        details["failed_in"] = "walk"
        details["fault"] = s.get("fault_reason")
        return False, details

    # Settle (board ramps cmd back to 0), then stop + damp to IDLE.
    sampler.set_phase("settle")
    time.sleep(args.settle_seconds)
    s = get_state(base)
    if s["state"] != "PLAYING":
        details["failed_in"] = "settle"
        details["fault"] = s.get("fault_reason")
        return False, details

    sampler.set_phase("damp")
    t_damp = time.monotonic()
    post(base, "stop", {})
    post(base, "damp", {})
    s = wait_for(base, lambda x: x["state"] == "IDLE", 6.0, "IDLE after damp")
    details["damp_to_idle_s"] = round(time.monotonic() - t_damp, 2)
    details["final_state"] = s["state"]
    details["duration_s"] = round(time.monotonic() - t_start, 2)
    return True, details


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="http://127.0.0.1:8077")
    ap.add_argument("--policy", default="Walk")
    ap.add_argument("--stand-seconds", type=float, default=10.0)
    ap.add_argument("--walk-seconds", type=float, default=3.0)
    ap.add_argument("--settle-seconds", type=float, default=0.6)
    ap.add_argument("--sample-hz", type=float, default=20.0)
    ap.add_argument("--play-timeout", type=float, default=15.0)
    ap.add_argument("--log-dir", default=DEFAULT_LOG_DIR)
    ap.add_argument("--no-reset", action="store_true",
                    help="skip the /sim/reset service call (needs rclpy otherwise)")
    ap.add_argument("--max-attempts", type=int, default=4)
    args = ap.parse_args()

    os.makedirs(args.log_dir, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    jsonl_path = os.path.join(args.log_dir, f"demo_{stamp}.jsonl")
    json_path = os.path.join(args.log_dir, f"demo_{stamp}.json")

    args.reset_client = SimResetClient()
    clock = ClockGuard()
    clock.start()

    attempts = []
    result = {"ok": False, "started_wall": datetime.datetime.now().isoformat(timespec="seconds"),
              "base": args.base, "policy": args.policy,
              "args": {k: v for k, v in vars(args).items() if k != "reset_client"},
              "jsonl": os.path.basename(jsonl_path)}

    with open(jsonl_path, "w", encoding="utf-8") as fh:
        sampler = Sampler(args.base, fh, args.sample_hz)
        sampler.start()
        ok = False
        try:
            for attempt in range(1, args.max_attempts + 1):
                sampler.attempt = attempt
                t_attempt = time.monotonic()
                try:
                    ok, details = attempt_once(args.base, args, sampler, attempt)
                except Exception as exc:  # noqa: BLE001
                    ok, details = False, {"attempt": attempt, "error": str(exc)}
                details["ok"] = ok
                details["clock_jumps_in_attempt"] = [
                    {"t_attempt_s": round(j["t_mono"] - t_attempt, 2),
                     "realtime_gap_s": j["realtime_gap_s"]}
                    for j in clock.jumps_since(t_attempt)]
                attempts.append(details)
                print(f"attempt {attempt}: {'OK' if ok else 'FAIL'} {json.dumps(details)}",
                      flush=True)
                if ok:
                    break
                # Recover for the next attempt: damp (if still active) + short pause.
                try:
                    s = get_state(args.base)
                    if s["state"] != "IDLE":
                        post(args.base, "damp", {})
                        wait_for(args.base, lambda x: x["state"] == "IDLE", 6.0, "IDLE (recover)")
                except Exception as exc:  # noqa: BLE001
                    print(f"recover warning: {exc}", flush=True)
                time.sleep(0.5)
        finally:
            sampler.stop()

    ok_attempt = next((a.get("attempt") for a in reversed(attempts) if a.get("ok")), None)
    ok_times = [r["t"] for r in sampler.records
                if r.get("attempt") == ok_attempt and "error" not in r]
    ok_max_gap = max((b - a for a, b in zip(ok_times, ok_times[1:])), default=0.0)
    phases = {}
    for ph in ("load", "reset", "arm", "stand", "walk", "settle", "damp"):
        ps = summarize_phase(sampler.records, ph, ok_attempt)
        if ps.get("samples"):
            phases[ph] = ps

    result.update({
        "ok": ok,
        "attempts": attempts,
        "phases": phases,
        "sample_count": len(sampler.records),
        "ok_attempt": ok_attempt,
        "ok_attempt_max_sample_gap_s": round(ok_max_gap, 3),
        "overall_max_sample_gap_s": round(sampler.max_gap_s, 3),
        "clock_jumps": clock.jumps,
        "run_id": next((a.get("run_id") for a in reversed(attempts) if a.get("run_id")), None),
        "finished_wall": datetime.datetime.now().isoformat(timespec="seconds"),
    })
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2)

    print(f"jsonl:   {jsonl_path}")
    print(f"summary: {json_path}")
    print(f"result:  {'DEMO OK' if ok else 'DEMO FAILED'}  attempts={len(attempts)} "
          f"clock_jumps={len(clock.jumps)} ok_max_gap={ok_max_gap:.2f}s "
          f"run_id={result['run_id']}")
    if not ok:
        print("last attempt:", json.dumps(attempts[-1]), flush=True)

    clock.stop()
    args.reset_client.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

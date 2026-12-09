"""JSONL run trace logger for the motion board.

One file per run under logs/ (relative to the board directory on the robot):
policy_trace_<run_id>.jsonl. Written from the control-loop thread; the web
server reads only, never writes. Non-blocking: logging errors never kill the loop.
"""
import json
import os
import time


class TraceLogger:
    def __init__(self, log_dir, run_id, decimation=5):
        self.path = None
        self.records_written = 0
        self._tick_counter = 0
        self._decimation = max(1, int(decimation))
        try:
            os.makedirs(log_dir, exist_ok=True)
            self.path = os.path.join(log_dir, f"policy_trace_{run_id}.jsonl")
            self._fh = open(self.path, "a", encoding="utf-8")
        except OSError:
            self._fh = None

    def log(self, record):
        if self._fh is None:
            return
        self._tick_counter += 1
        if self._tick_counter % self._decimation and record.get("event") is None:
            return
        try:
            # default=float: ROS msg fields arrive as numpy float32 scalars —
            # without this the trace crashes the control tick (probed 2026-12-03)
            self._fh.write(json.dumps(record, default=float) + "\n")
            self._fh.flush()
            self.records_written += 1
        except OSError:
            self._fh = None

    def close(self):
        if self._fh is not None:
            try:
                self._fh.close()
            except OSError:
                pass
            self._fh = None


def new_run_id(policy_name):
    return f"{policy_name}_{time.strftime('%Y%m%d_%H%M%S')}"

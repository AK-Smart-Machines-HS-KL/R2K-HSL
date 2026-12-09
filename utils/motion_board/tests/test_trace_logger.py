import json
import os
import shutil
import sys

import numpy as np
import pytest

BOARD_ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), ".."))
if BOARD_ROOT not in sys.path:
    sys.path.insert(0, BOARD_ROOT)

from backend.trace_logger import TraceLogger, new_run_id


def test_trace_logger_accepts_numpy_float32():
    """ROS msg fields arrive as numpy float32 scalars — the control tick must
    never die on JSON serialization (live-probed 2026-12-03: the fourth and
    final crash of this class)."""
    log_dir = os.path.join(os.path.dirname(__file__), "_tmp_logs")
    shutil.rmtree(log_dir, ignore_errors=True)
    logger = TraceLogger(log_dir, new_run_id("unittest"))
    record = {
        "event": None,
        "pitch": round(np.float32(-0.032), 3),
        "roll": np.float32(0.005),
        "temp_max": np.int8(44),
        "nested": {"q": np.float32(0.8)},
    }
    for _ in range(20):
        logger.log(record)
    logger.log({"event": "damping", "ok": True, "message": "skipped"})
    with open(logger.path, "r", encoding="utf-8") as f:
        lines = [json.loads(l) for l in f if l.strip()]
    # decimation=5: ticks 5,10,15,20 write + the event record = 5
    assert logger.records_written == 5
    assert lines[0]["pitch"] == pytest.approx(-0.032, abs=1e-3)
    assert lines[0]["roll"] == pytest.approx(0.005, abs=1e-3)
    assert lines[-1]["event"] == "damping"
    logger.close()
    shutil.rmtree(log_dir, ignore_errors=True)


def test_new_run_id_format():
    rid = new_run_id("Walk")
    assert rid.startswith("Walk_2")
    assert "_" in rid

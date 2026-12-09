import pytest

from backend.safety import (BoardStateMachine, Watchdog, SafetyError,
                            STATE_IDLE, STATE_PREPARING, STATE_ARMED, STATE_PLAYING, STATE_FAULT)


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Cfg:
    low_state_timeout_s = 0.2
    temp_warn_c = 55.0
    temp_stop_c = 70.0
    upright_roll_max_rad = 0.35
    upright_pitch_max_rad = 0.35


def machine():
    clk = FakeClock()
    return BoardStateMachine(now=clk), clk


def test_happy_path():
    m, _ = machine()
    m.command("arm")
    assert m.state == STATE_PREPARING
    m.command("prepare_done")
    assert m.state == STATE_ARMED
    m.command("play")
    assert m.state == STATE_PLAYING
    m.command("stop")
    assert m.state == STATE_ARMED


def test_damp_from_any_state_reaches_idle():
    m, _ = machine()
    m.command("damp")
    assert m.state == STATE_IDLE
    for setup in ("armed", "playing"):
        m, _ = machine()
        m.command("arm")
        m.command("prepare_done")
        if setup == "playing":
            m.command("play")
        m.command("damp")
        assert m.state == STATE_FAULT
        m.command("damped")
        assert m.state == STATE_IDLE


def test_invalid_transitions_raise():
    m, _ = machine()
    with pytest.raises(SafetyError):
        m.command("play")
    m.command("arm")
    with pytest.raises(SafetyError):
        m.command("arm")


def test_force_fault_idempotent():
    m, _ = machine()
    assert m.force_fault("low_state stale")
    assert not m.force_fault("second")
    assert m.state == STATE_FAULT
    assert m.fault_reason == "low_state stale"


def test_play_twice_raises():
    m, _ = machine()
    m.command("arm")
    m.command("prepare_done")
    m.command("play")
    with pytest.raises(SafetyError):
        m.command("play")


def test_watchdog_staleness():
    w = Watchdog(Cfg())
    now = 500.0
    assert w.check(now, now - 0.05, 0, 40) == []
    faults = w.check(now, now - 0.3, 0, 40)
    assert len(faults) == 1 and "stale" in faults[0]


def test_watchdog_fall_and_temp():
    w = Watchdog(Cfg())
    now = 500.0
    faults = w.check(now, now, 2, 40)
    assert any("fall" in f for f in faults)
    faults = w.check(now, now, 0, 71)
    assert any("temperature" in f for f in faults)
    assert w.check(now, now, 0, 40) == []


def test_watchdog_warnings_and_upright():
    w = Watchdog(Cfg())
    assert w.warnings(40) == []
    assert len(w.warnings(60)) == 1
    assert w.is_upright(0.1, 0.2)
    assert not w.is_upright(0.5, 0.0)
    assert not w.is_upright(0.0, -0.4)


def test_seconds_in_state_advances():
    m, clk = machine()
    m.command("arm")
    clk.t += 2.5
    assert abs(m.seconds_in_state() - 2.5) < 1e-6

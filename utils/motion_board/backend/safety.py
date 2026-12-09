"""Safety state machine and watchdogs for the K1 motion board.

Pure logic, no ROS imports — the rclpy node feeds it events and executes the
approved transitions (RPC mode changes, LowCmd publishing).
"""
import time

STATE_IDLE = "IDLE"
STATE_PREPARING = "PREPARING"
STATE_ARMED = "ARMED"
STATE_PLAYING = "PLAYING"
STATE_FAULT = "FAULT"

FALL_IS_READY = 0
FALL_IS_FALLING = 1
FALL_HAS_FALLEN = 2
FALL_IS_GETTING_UP = 3

TRANSITIONS = {
    "arm": {STATE_IDLE: STATE_PREPARING},
    "prepare_done": {STATE_PREPARING: STATE_ARMED},
    "play": {STATE_ARMED: STATE_PLAYING},
    "stop": {STATE_PLAYING: STATE_ARMED},
    "damp": {STATE_IDLE: STATE_IDLE, STATE_PREPARING: STATE_FAULT,
             STATE_ARMED: STATE_FAULT, STATE_PLAYING: STATE_FAULT},
    "fault": {STATE_IDLE: STATE_FAULT, STATE_PREPARING: STATE_FAULT,
              STATE_ARMED: STATE_FAULT, STATE_PLAYING: STATE_FAULT},
    "damped": {STATE_FAULT: STATE_IDLE},
}


class SafetyError(RuntimeError):
    pass


class BoardStateMachine:
    def __init__(self, now=None):
        self.now = now or time.monotonic
        self.state = STATE_IDLE
        self.fault_reason = None
        self.state_since = self.now()
        self.play_started_at = None

    def command(self, name):
        target = TRANSITIONS.get(name, {}).get(self.state)
        if target is None:
            raise SafetyError(f"command '{name}' invalid in state {self.state}")
        if target == STATE_FAULT:
            self.fault_reason = self.fault_reason or name
        if target == STATE_PLAYING:
            self.play_started_at = self.now()
        self._enter(target)

    def force_fault(self, reason):
        if self.state == STATE_FAULT:
            return False
        self.fault_reason = reason
        self._enter(STATE_FAULT)
        return True

    def _enter(self, state):
        self.state = state
        self.state_since = self.now()

    def seconds_in_state(self):
        return self.now() - self.state_since

    def is_publishing(self):
        return self.state in (STATE_PREPARING, STATE_ARMED, STATE_PLAYING)

    def is_active(self):
        return self.state in (STATE_ARMED, STATE_PLAYING)


class Watchdog:
    """Rate-based staleness + fall + temperature monitor.

    /low_state carries NO timestamp field (probed 2026-12-02), so staleness is
    wall-clock age of the last received message.
    """

    def __init__(self, cfg):
        self.cfg = cfg

    def check(self, now, last_low_state_time, fall_state, max_temp):
        if fall_state is None and last_low_state_time is None:
            return []
        faults = []
        if last_low_state_time is not None:
            age = now - last_low_state_time
            if age > self.cfg.low_state_timeout_s:
                faults.append(f"low_state stale {age * 1000:.0f} ms "
                              f"(> {self.cfg.low_state_timeout_s * 1000:.0f} ms)")
        if fall_state is not None and fall_state != FALL_IS_READY:
            faults.append(f"fall_down_state={fall_state}")
        if max_temp is not None and max_temp >= self.cfg.temp_stop_c:
            faults.append(f"motor temperature {max_temp:.0f} C "
                          f">= stop {self.cfg.temp_stop_c:.0f} C")
        return faults

    def warnings(self, max_temp):
        if max_temp is not None and max_temp >= self.cfg.temp_warn_c:
            return [f"motor temperature {max_temp:.0f} C "
                    f">= warn {self.cfg.temp_warn_c:.0f} C"]
        return []

    def is_upright(self, roll_rad, pitch_rad):
        return (abs(roll_rad) <= self.cfg.upright_roll_max_rad
                and abs(pitch_rad) <= self.cfg.upright_pitch_max_rad)

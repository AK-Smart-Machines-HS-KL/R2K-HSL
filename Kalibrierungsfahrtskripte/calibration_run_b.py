"""Kalibrierungsfahrt B: sendet vier RAW_ANGLE-Messages an HeadControl.

Standard: nur Vorschau, keine ROS-Kommunikation. --execute aktiviert Hardware.
Voraussetzungen: K1 steht sicher, Soccer-Modus mit Vorzeichen aus headControl.py,
HeadControl-Node läuft, keine konkurrierenden Bewegungs-/Kopfsteuerungen.
"""

import argparse
import math
import time

from calibration_angles import (
    add_geometry_arguments, targets_from_args, print_targets, check_limits,
)

HOLD_TIME = 5.0              # Sekunden je Blickziel nach Sollwert-Rückmeldung
FEEDBACK_TIMEOUT = 10.0       # Sekunden bis zur Sollwert-Rückmeldung
STATE_MAX_AGE = 3.0          # Maximales Alter der HeadState-Rückmeldung
ANGLE_TOLERANCE = 0.1     # Toleranz beim Vergleich der Sollwerte [rad]
ROBOT_PREFIX = 'Kev1n'       # Wie in headControl.py


def run_on_robot(targets, prefix, hold_time, feedback_timeout, ros_args):
    # ROS-Imports erst bei --execute: Vorschau funktioniert auch ohne ROS2.
    import rclpy
    from rclpy.node import Node
    from rclpy.signals import SignalHandlerOptions
    from k1_skills_msgs.msg import HeadControlCmd, HeadState

    class CalibrationRunB(Node):
        def __init__(self):
            super().__init__('calibration_run_b')
            self.publisher = self.create_publisher(
                HeadControlCmd, f'/{prefix}/HeadControl', 10)
            self.state_subscription = self.create_subscription(
                HeadState, f'/{prefix}/head_state', self.on_state, 10)
            self.state = None
            self.state_time = 0.0
            self.sent_command = False

        def on_state(self, msg):
            self.state = msg
            self.state_time = time.monotonic()

        def spin(self):
            if not rclpy.ok():
                raise RuntimeError('ROS2-Kontext beendet.')
            rclpy.spin_once(self, timeout_sec=0.1)

        def wait_until(self, predicate, timeout, error):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                self.spin()
                if predicate():
                    return
            raise RuntimeError(error)

        def fresh_state(self):
            return (self.state is not None and
                    time.monotonic() - self.state_time <= STATE_MAX_AGE)

        def matches_target(self, target, sent_at):
            # HeadState enthält Sollwinkel im RPC-Frame, NICHT Ist-Gelenkwinkel.
            # headControl.py multipliziert pitch_rad beim Empfang mit -1.
            return (self.fresh_state() and self.state_time >= sent_at and
                    self.state.current_mode == HeadControlCmd.MODE_RAW_ANGLE and
                    abs(self.state.current_yaw_rad - target.yaw_rad) <= ANGLE_TOLERANCE and
                    abs(self.state.current_pitch_rad + target.pitch_rad) <= ANGLE_TOLERANCE)

        def look_at(self, target):
            if not self.fresh_state() or self.publisher.get_subscription_count() == 0:
                raise RuntimeError('HeadControl nicht erreichbar.')
            msg = HeadControlCmd()
            msg.mode = HeadControlCmd.MODE_RAW_ANGLE
            msg.yaw_rad = target.yaw_rad
            msg.pitch_rad = target.pitch_rad
            msg.abort = False
            self.get_logger().info(
                f'{target.name}: yaw={msg.yaw_rad:.4f}, pitch={msg.pitch_rad:.4f} rad')
            sent_at = time.monotonic()
            self.sent_command = True
            self.publisher.publish(msg)
            self.wait_until(lambda: self.matches_target(target, sent_at),
                            feedback_timeout,
                            f'Keine passende Sollwert-Rückmeldung: {target.name}')
            self.get_logger().info(f'{target.name}: Sollwert bestätigt; Haltezeit beginnt.')
            end = time.monotonic() + hold_time
            while time.monotonic() < end:
                self.spin()
                if not self.matches_target(target, sent_at):
                    raise RuntimeError('HeadState fehlt oder Sollwert wurde verändert.')

        def run(self):
            self.wait_until(lambda: self.publisher.get_subscription_count() > 0
                            and self.fresh_state(), feedback_timeout,
                            'HeadControl-Node oder HeadState nicht gefunden.')
            if self.state.current_mode != HeadControlCmd.MODE_ABORT:
                raise RuntimeError('HeadControl ist nicht im ABORT/Halte-Modus. '
                                   'Andere Kopfsteuerung zuerst beenden.')
            for target in targets:
                self.look_at(target)
            self.get_logger().info('Alle vier Blickziele wurden kommandiert.')

        def abort(self):
            # Best effort: ABORT hält laut vorhandenem Controller die letzte Pose.
            # Kein Hardware-Not-Aus und keine Garantie bei Kommunikationsverlust.
            msg = HeadControlCmd()
            msg.mode = HeadControlCmd.MODE_ABORT
            msg.abort = True
            self.publisher.publish(msg)
            sent_at = time.monotonic()
            self.wait_until(lambda: self.fresh_state() and self.state_time >= sent_at
                            and self.state.current_mode == HeadControlCmd.MODE_ABORT,
                            feedback_timeout, 'ABORT wurde nicht bestätigt.')
            self.get_logger().info('ABORT/Halten vom HeadControl bestätigt.')

    # Ctrl+C soll den finally-Block noch mit aktivem ROS-Kontext erreichen.
    rclpy.init(args=ros_args, signal_handler_options=SignalHandlerOptions.NO)
    node = None
    success = False
    try:
        node = CalibrationRunB()
        node.run()
        success = True
    except KeyboardInterrupt:
        print('Versuch manuell abgebrochen.')
    except RuntimeError as exc:
        print(f'Versuch abgebrochen: {exc}')
    finally:
        if node is not None:
            if node.sent_command:
                try:
                    node.abort()
                except (Exception, KeyboardInterrupt) as exc:
                    success = False
                    print(f'WARNUNG: ABORT nicht bestätigt: {exc}. Roboter vor Ort prüfen.')
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    return 0 if success else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_geometry_arguments(parser)
    parser.add_argument('--robot-prefix', default=ROBOT_PREFIX)
    parser.add_argument('--hold-time', type=float, default=HOLD_TIME)
    parser.add_argument('--feedback-timeout', type=float, default=FEEDBACK_TIMEOUT)
    parser.add_argument('--execute', action='store_true', help='Echte ROS2-Befehle senden.')
    args, ros_args = parser.parse_known_args()
    if ros_args and ros_args[0] != '--ros-args':
        parser.error(f'Unbekannte Argumente: {ros_args}')
    prefix = args.robot_prefix.strip('/')
    if not prefix or not all(math.isfinite(v) and v > 0 for v in
                             (args.hold_time, args.feedback_timeout)):
        parser.error('Namespace, Haltezeit und Timeout prüfen.')
    try:
        targets = targets_from_args(args)
    except ValueError as exc:
        parser.error(str(exc))
    print_targets(targets)
    if not all(check_limits(t) for t in targets):
        print('Abbruch: Mindestens ein Blickziel überschreitet die K1-Winkelgrenzen.')
        return 1
    print(f'\nTopic: /{prefix}/HeadControl')
    for t in targets:
        print(f'{t.name}: {{mode: 5, yaw_rad: {t.yaw_rad:.6f}, '
              f'pitch_rad: {t.pitch_rad:.6f}, abort: false}}')
    print('Ende: {mode: 0, abort: true}')
    if not args.execute:
        print('\nVorschau: Es wurden keine ROS2-Messages gesendet.')
        return 0
    return run_on_robot(targets, prefix, args.hold_time,
                        args.feedback_timeout, ros_args)


if __name__ == '__main__':
    raise SystemExit(main())

"""Kalibrierungsfahrt B: geometrische Blickwinkel ohne ROS oder Detektionen."""

import argparse
import math
from dataclasses import dataclass

# Messwerte vor Ort anpassen. Alle Längen in Metern.
FIELD_WIDTH = 4.0            # Feldmodell aus dem Messplan
FIELD_LENGTH = 6.0           # Feldmodell aus dem Messplan
ROBOT_DISTANCE = 1.5         # Abstand zur Mittellinie
BALL_DISTANCE = 3.0          # Horizontaler Abstand zum Ball, geradeaus
CAMERA_HEIGHT = 0.85         # Näherung aus headControl.py
BALL_TARGET_HEIGHT = 0.0     # Bodenprojektion, wie in headControl.py

# Grenzen aus headControl.py (RPC-Frame, Soccer-Modus).
YAW_LIMIT = 1.0
RPC_PITCH_MIN = -0.33
RPC_PITCH_MAX = 0.86


@dataclass(frozen=True)
class LookTarget:
    name: str
    x: float
    y: float
    z: float
    yaw_rad: float
    pitch_rad: float


def calculate_angles(x, y, z=0.0, camera_height=CAMERA_HEIGHT):
    """Roboterframe: x vorwärts, y links, z aufwärts.

    Rückgabe im Modellframe der HeadControlCmd-Message:
    +Yaw = links, +Pitch = oben. Winkel in rad.
    Vereinfacht: Kamera über Roboterursprung, optische Achse neutral horizontal.
    """
    if not all(math.isfinite(v) for v in (x, y, z, camera_height)):
        raise ValueError("Koordinaten und Kamerahöhe müssen endlich sein.")
    distance = math.hypot(x, y)
    if distance <= 0 or camera_height <= 0:
        raise ValueError("Horizontaler Abstand und Kamerahöhe müssen positiv sein.")
    yaw = math.atan2(y, x)
    pitch = math.atan2(z - camera_height, distance)
    return yaw, pitch


def calculate_targets(field_width=FIELD_WIDTH, robot_distance=ROBOT_DISTANCE,
                      ball_distance=BALL_DISTANCE, camera_height=CAMERA_HEIGHT,
                      ball_target_height=BALL_TARGET_HEIGHT):
    """K1 auf der Feldlängsachse, Blick zum gegnerischen Tor; Ball geradeaus."""
    if not all(math.isfinite(v) and v > 0 for v in
               (field_width, robot_distance, ball_distance, camera_height)):
        raise ValueError("Feldbreite, Abstände und Kamerahöhe müssen positiv sein.")
    if not math.isfinite(ball_target_height) or ball_target_height < 0:
        raise ValueError("Ball-Zielhöhe muss endlich und nicht negativ sein.")
    points = [
        ("T-Cross links", robot_distance, field_width / 2, 0.0),
        ("T-Cross rechts", robot_distance, -field_width / 2, 0.0),
        ("Mittelpunkt", robot_distance, 0.0, 0.0),
        ("Ball", ball_distance, 0.0, ball_target_height),
    ]
    return [LookTarget(name, x, y, z, *calculate_angles(x, y, z, camera_height))
            for name, x, y, z in points]


def check_limits(target):
    """Prüft die Winkel nach Vorzeichenumrechnung von headControl.py."""
    # K1_SIGN_YAW = +1, K1_SIGN_PITCH = -1 (Soccer-Modus).
    rpc_yaw = target.yaw_rad
    rpc_pitch = -target.pitch_rad
    return (abs(rpc_yaw) <= YAW_LIMIT and
            RPC_PITCH_MIN <= rpc_pitch <= RPC_PITCH_MAX)


def print_targets(targets):
    print(f"{'Ziel':18} {'Distanz[m]':>10} {'Yaw[deg]':>10} {'Pitch[deg]':>11} "
          f"{'Yaw[rad]':>10} {'Pitch[rad]':>11}  Grenze")
    for t in targets:
        print(f"{t.name:18} {math.hypot(t.x,t.y):10.3f} "
              f"{math.degrees(t.yaw_rad):10.2f} {math.degrees(t.pitch_rad):11.2f} "
              f"{t.yaw_rad:10.4f} {t.pitch_rad:11.4f}  "
              f"{'OK' if check_limits(t) else 'NICHT ERREICHBAR'}")


def add_geometry_arguments(parser):
    parser.add_argument('--field-width', type=float, default=FIELD_WIDTH)
    parser.add_argument('--robot-distance', type=float, default=ROBOT_DISTANCE)
    parser.add_argument('--ball-distance', type=float, default=BALL_DISTANCE)
    parser.add_argument('--camera-height', type=float, default=CAMERA_HEIGHT)
    parser.add_argument('--ball-target-height', type=float, default=BALL_TARGET_HEIGHT)


def targets_from_args(args):
    return calculate_targets(args.field_width, args.robot_distance,
                             args.ball_distance, args.camera_height,
                             args.ball_target_height)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    add_geometry_arguments(parser)
    args = parser.parse_args()
    try:
        targets = targets_from_args(args)
    except ValueError as exc:
        parser.error(str(exc))
    print_targets(targets)
    if not all(check_limits(t) for t in targets):
        raise SystemExit(1)

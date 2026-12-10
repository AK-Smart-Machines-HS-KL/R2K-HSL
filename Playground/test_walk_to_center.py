#!/usr/bin/env python3

import argparse
import json
import math
import time
import uuid

DISTANCE = 1.5       # m, Abstand zum Mittelpunkt
SPEED = 0.5         # m/s, Sollgeschwindigkeit
MOVE_HZ = 10.0       # Bewegungsbefehle pro Sekunde
TOPIC = '/LocoApiTopicReq'


def run_on_robot(distance, speed, topic, ros_args):
    import rclpy
    from rclpy.node import Node
    from rclpy.signals import SignalHandlerOptions
    from booster_msgs.msg import RpcReqMsg

    class WalkTest(Node):
        def __init__(self):
            super().__init__('test_walk_to_center')
            self.publisher = self.create_publisher(RpcReqMsg, topic, 10)
            self.move_sent = False

        def publish_move(self, vx):
            msg = RpcReqMsg()
            msg.uuid = 'walk_' + uuid.uuid4().hex[:12]
            msg.header = json.dumps({'api_id': 2001})
            msg.body = json.dumps({'vx': vx, 'vy': 0.0, 'vyaw': 0.0})
            self.publisher.publish(msg)

        def wait_for_subscriber(self):
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                if not rclpy.ok():
                    raise RuntimeError('ROS2-Kontext beendet.')
                if self.publisher.get_subscription_count() > 0:
                    return
                rclpy.spin_once(self, timeout_sec=0.1)
            raise RuntimeError(f'Kein Subscriber auf {topic}.')

        def walk(self):
            self.wait_for_subscriber()
            duration = distance / speed
            self.get_logger().info(f'Geradeaus: {distance:.2f} m, {speed:.2f} m/s, {duration:.2f} s')
            end = time.monotonic() + duration
            while time.monotonic() < end:
                if not rclpy.ok() or self.publisher.get_subscription_count() == 0:
                    raise RuntimeError('ROS2-Verbindung verloren.')
                self.move_sent = True
                self.publish_move(speed)
                time.sleep(min(1.0 / MOVE_HZ, max(0.0, end - time.monotonic())))

        def stop_motion(self):
            # Nullgeschwindigkeit mehrfach senden, auch bei Abbruch.
            for _ in range(5):
                self.publish_move(0.0)
                time.sleep(0.1)
            if self.publisher.get_subscription_count() == 0:
                raise RuntimeError('Kein Subscriber mehr; Stopp nicht absicherbar.')
            self.get_logger().info('Stoppbefehle gesendet (keine Istwert-Bestätigung).')

    rclpy.init(args=ros_args, signal_handler_options=SignalHandlerOptions.NO)
    node = None
    success = False
    try:
        node = WalkTest()
        node.walk()
        success = True
    except KeyboardInterrupt:
        print('Manuell abgebrochen.')
    except Exception as exc:
        print(f'Abbruch: {exc}')
    finally:
        if node is not None:
            if node.move_sent:
                try:
                    node.stop_motion()
                except (Exception, KeyboardInterrupt) as exc:
                    success = False
                    print(f'WARNUNG: Stopp nicht abgesichert: {exc}. Roboter vor Ort stoppen.')
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    return 0 if success else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--distance', type=float, default=DISTANCE)
    parser.add_argument('--speed', type=float, default=SPEED)
    parser.add_argument('--motion-topic', default=TOPIC)
    parser.add_argument('--execute', action='store_true',
                        help='Echte Bewegungsbefehle senden.')
    args, ros_args = parser.parse_known_args()
    if ros_args and ros_args[0] != '--ros-args':
        parser.error(f'Unbekannte Argumente: {ros_args}')
    if not math.isfinite(args.distance) or not 0 < args.distance <= 3.0:
        parser.error('Strecke muss >0 und <=3 m sein.')
    if not math.isfinite(args.speed) or not 0 < args.speed <= 0.3:
        parser.error('Testgeschwindigkeit muss >0 und <=0.3 m/s sein.')
    duration = args.distance / args.speed
    if duration > 30.0:
        parser.error('Maximale Soll-Laufzeit: 30 Sekunden.')
    print(f'Topic: {args.motion_topic}')
    print(f'Sollstrecke: {args.distance:.2f} m')
    print(f'Sollgeschwindigkeit: {args.speed:.2f} m/s')
    print(f'Soll-Laufzeit: {duration:.2f} s')
    if not args.execute:
        print('Vorschau: Keine ROS2-Messages gesendet.')
        return 0
    # Kein automatischer Moduswechsel. Vor Ort muss der Move-Modus geprüft sein.
    print('Nur mit freiem Laufweg, sicherem Stand und erreichbarem Not-Aus starten.')
    try:
        if input('Move-fähiger Modus geprüft, andere Bewegungssteuerung aus? [ja/N] ').strip().lower() != 'ja':
            print('Keine Bewegung ausgelöst.')
            return 1
    except (EOFError, KeyboardInterrupt):
        return 1
    return run_on_robot(args.distance, args.speed, args.motion_topic, ros_args)


if __name__ == '__main__':
    raise SystemExit(main())

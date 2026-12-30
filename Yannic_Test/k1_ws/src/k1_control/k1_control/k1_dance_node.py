import json
import math
import time
import uuid
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy

from booster_msgs.msg import RpcReqMsg
from booster_interface.msg import LowCmd, MotorCmd

K1_JOINT_COUNT = 22


class K1DanceNode(Node):
    def __init__(self):
        super().__init__('k1_dance_node')

        # Exakt dasselbe QoS-Profil wie in board_node.py für /joint_ctrl
        joint_qos = QoSProfile(
            depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.VOLATILE,
        )

        self.cmd_pub = self.create_publisher(LowCmd, '/joint_ctrl', joint_qos)
        self.rpc_pub = self.create_publisher(RpcReqMsg, '/LocoApiTopicReq', 10)

        self.start_time = time.monotonic()
        self.mode_switched = False

        # Timer läuft mit 50 Hz (alle 0.02 Sekunden) für flüssige Bewegungen
        self.timer = self.create_timer(0.02, self.dance_step)
        self.get_logger().info('K1 Dance Node gestartet!')

    # Switched die Modi von selbst
    def switch_to_custom_mode(self):
        for mode in (1, 3):  # Erst PREPARE (1), dann CUSTOM (3)
            req = RpcReqMsg()
            req.uuid = f'dance_{uuid.uuid4().hex[:8]}'
            req.header = json.dumps({'api_id': 2000})
            req.body = json.dumps({'mode': mode})
            self.rpc_pub.publish(req)
            time.sleep(0.2)

        self.mode_switched = True
        self.get_logger().info('Modus automatisch auf CUSTOM (3) geschaltet – Tanz startet!')

    def dance_step(self):
        if not self.mode_switched:
            self.switch_to_custom_mode()
            self.start_time = time.monotonic()
            return

        t = time.monotonic() - self.start_time
        fade = min(t / 2.0, 1.0)  # Sanftes Einblenden in den ersten 2 Sekunden
        beat = 3.0 * t            # Tanz-Tempo (~140 BPM)

        q = [0.0] * K1_JOINT_COUNT

        # 1. Kopf: links/rechts schwenken + im Takt nicken
        q[0] = fade * 0.45 * math.sin(beat * 0.5)
        q[1] = fade * 0.25 * math.sin(beat)

        # 2. Linker Arm: Schulter schwingt, seitlich heben, Ellbogen beugen
        q[2] = fade * 0.7 * math.sin(beat)
        q[3] = fade * (0.6 + 0.4 * math.sin(beat * 0.5))
        q[4] = fade * (-0.9 - 0.5 * math.cos(beat))

        # 3. Rechter Arm: gegengleich zum linken Arm
        q[6] = fade * (-0.7 * math.sin(beat))
        q[7] = fade * (-0.6 - 0.4 * math.sin(beat * 0.5))
        q[8] = fade * (-0.9 + 0.5 * math.cos(beat))

        # 4. Beine: symmetrisches Wippen in den Knien (hält den Schwerpunkt stabil)
        squat = fade * 0.22 * (1.0 - math.cos(beat))
        q[10] = -0.5 * squat   # Linke Hüfte
        q[13] = squat          # Linkes Knie
        q[14] = -0.5 * squat   # Linker Knöchel
        q[16] = -0.5 * squat   # Rechte Hüfte
        q[19] = squat          # Rechtes Knie
        q[20] = -0.5 * squat   # Rechter Knöchel

        # Nachricht an /joint_ctrl zusammenbauen
        msg = LowCmd()
        msg.cmd_type = 1
        for i in range(K1_JOINT_COUNT):
            mc = MotorCmd()
            mc.mode = 0
            mc.q = float(q[i])
            mc.dq = 0.0
            mc.tau = 0.0
            # Beine etwas steifer (kp=90) als Arme/Kopf (kp=45)
            mc.kp = 90.0 if i >= 10 else 45.0
            mc.kd = 3.0 if i >= 10 else 1.8
            mc.weight = 0.0
            msg.motor_cmd.append(mc)

        self.cmd_pub.publish(msg)


def main(args=None):
    rclpy.init(args=args)
    node = K1DanceNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()

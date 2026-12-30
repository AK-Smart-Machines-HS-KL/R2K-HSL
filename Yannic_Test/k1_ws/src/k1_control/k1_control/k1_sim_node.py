import os
import json
import math
import time
import threading
import mujoco
import mujoco.viewer
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy
from ament_index_python.packages import get_package_share_directory

#booster_msgs-Paket existiert nur RpcReqMsg (während euer Team auf dem echten Roboter eine eigene booster_msgs-Version mit RpcRespMsg hat)
try:
    from booster_msgs.msg import RpcReqMsg, RpcRespMsg
except ImportError:
    from booster_msgs.msg import RpcReqMsg
    RpcRespMsg = RpcReqMsg

from booster_interface.msg import LowState, LowCmd, MotorState, FallDownState
from std_srvs.srv import Empty

K1_JOINT_COUNT = 22
MODE_DAMPING = 0
MODE_PREPARE = 1
MODE_WALKING = 2
MODE_CUSTOM = 3


class K1MujocoSimNode(Node):

    def __init__(self):
        super().__init__('k1_mujoco_sim')

        pkg_share = get_package_share_directory('k1_control')
        xml_path = os.path.join(pkg_share, 'models', 'K1_22dof.xml')
        self.model = mujoco.MjModel.from_xml_path(xml_path)
        self.data = mujoco.MjData(self.model)

        # Aktueller Zustand der Firmware-Simulation
        self.current_mode = MODE_DAMPING
        self.current_body_control = 0
        self.last_low_cmd = None
        self.cmd_lock = threading.Lock()

        # Exakt dieselben QoS-Profile wie in board_node.py
        low_qos = QoSProfile(
            depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.TRANSIENT_LOCAL,
        )
        joint_qos = QoSProfile(
            depth=1,
            reliability=ReliabilityPolicy.RELIABLE,
            durability=DurabilityPolicy.VOLATILE,
        )

        # Publisher (Sim -> MotionBoard)
        self.low_pub = self.create_publisher(LowState, '/low_state', low_qos)
        self.fall_pub = self.create_publisher(FallDownState, '/fall_down', low_qos)
        self.rpc_pub = self.create_publisher(RpcRespMsg, '/LocoApiTopicResp', 10)

        # Subscriber (MotionBoard -> Sim)
        self.cmd_sub = self.create_subscription(LowCmd, '/joint_ctrl', self._joint_ctrl_cb, joint_qos)
        self.rpc_sub = self.create_subscription(RpcReqMsg, '/LocoApiTopicReq', self._rpc_req_cb, 10)

        self.get_logger().info('K1 MuJoCo Sim bereit (Startmodus: DAMPING)')
        self.reset_srv = self.create_service(Empty, '/reset_sim', self._reset_srv_cb)



    def _rpc_req_cb(self, req):
        header = json.loads(req.header or '{}')
        body = json.loads(req.body or '{}')
        api_id = header.get('api_id')

        resp = RpcRespMsg()
        resp.uuid = req.uuid
        resp_body = {}

        if api_id == 2000:  # API_CHANGE_MODE
            new_mode = int(body.get('mode', MODE_DAMPING))
            self.current_mode = new_mode
            self.current_body_control = 2 if new_mode == MODE_PREPARE else 0
            resp.header = json.dumps({'status': 0})
            self.get_logger().info(f'RPC ChangeMode -> {new_mode}')

        elif api_id == 2018:  # API_GET_STATUS
            resp.header = json.dumps({'status': 0})
            resp_body = {
                'current_mode': self.current_mode,
                'current_body_control': self.current_body_control,
            }

        else:
            resp.header = json.dumps({'status': 0})

        resp.body = json.dumps(resp_body)
        self.rpc_pub.publish(resp)



    def _joint_ctrl_cb(self, msg):
        if len(msg.motor_cmd) < K1_JOINT_COUNT:
            return
        with self.cmd_lock:
            self.last_low_cmd = msg



    def publish_state(self):
        # 1. Quaternion (w, x, y, z) aus MuJoCo in Roll, Pitch, Yaw umrechnen
        qw, qx, qy, qz = self.data.qpos[3:7]
        roll = math.atan2(2.0 * (qw * qx + qy * qz), 1.0 - 2.0 * (qx * qx + qy * qy))
        sinp = max(-1.0, min(1.0, 2.0 * (qw * qy - qz * qx)))
        pitch = math.asin(sinp)
        yaw = math.atan2(2.0 * (qw * qz + qx * qy), 1.0 - 2.0 * (qy * qy + qz * qz))

        low_msg = LowState()
        low_msg.imu_state.rpy = [float(roll), float(pitch), float(yaw)]
        low_msg.imu_state.gyro = [float(w) for w in self.data.qvel[3:6]]
        low_msg.imu_state.acc = [0.0, 0.0, 9.81]

        # 2. Alle 22 Gelenkzustände befüllen
        for i in range(K1_JOINT_COUNT):
            ms = MotorState()
            ms.mode = self.current_mode
            ms.q = float(self.data.qpos[7 + i])
            ms.dq = float(self.data.qvel[6 + i])
            ms.ddq = 0.0
            ms.tau_est = float(self.data.ctrl[i])
            ms.temperature = 30
            ms.lost = 0
            low_msg.motor_state_serial.append(ms)
            low_msg.motor_state_parallel.append(ms)

        self.low_pub.publish(low_msg)

        # 3. Sturz-Status melden (0 = aufrecht / IS_READY, 1 = gefallen)
        fall_msg = FallDownState()
        is_fallen = abs(roll) > 0.8 or abs(pitch) > 0.8
        fall_msg.fall_down_state = 1 if is_fallen else 0
        fall_msg.is_recovery_available = False
        self.fall_pub.publish(fall_msg)



    def apply_motor_control(self):
        with self.cmd_lock:
            cmd = self.last_low_cmd

        for i in range(K1_JOINT_COUNT):
            q_curr = self.data.qpos[7 + i]
            dq_curr = self.data.qvel[6 + i]

            if self.current_mode == MODE_CUSTOM and cmd is not None:
                mc = cmd.motor_cmd[i]
                torque = mc.tau + mc.kp * (mc.q - q_curr) + mc.kd * (0.0 - dq_curr)
            elif self.current_mode in (MODE_PREPARE, MODE_WALKING):
                torque = 80.0 * (0.0 - q_curr) + 3.0 * (0.0 - dq_curr)
            else:
                torque = -1.5 * dq_curr

            self.data.ctrl[i] = torque



    def _reset_srv_cb(self, request, response):
        self.reset_robot()
        return response

    def reset_robot(self):
        with self.cmd_lock:
            mujoco.mj_resetData(self.model, self.data)
            self.last_low_cmd = None
        self.current_mode = MODE_PREPARE
        self.current_body_control = 2
        self.get_logger().info('Roboter über /reset_sim auf Startposition zurückgesetzt!')



def main(args=None):
    rclpy.init(args=args)
    node = K1MujocoSimNode()

    spin_thread = threading.Thread(target=rclpy.spin, args=(node,), daemon=True)
    spin_thread.start()

    with mujoco.viewer.launch_passive(node.model, node.data) as viewer:
        step = 0
        while viewer.is_running() and rclpy.ok():
            step_start = time.time()

            node.apply_motor_control()
            mujoco.mj_step(node.model, node.data)
            viewer.sync()

            step += 1
            if step % 5 == 0:
                node.publish_state()

            time_until_next = node.model.opt.timestep - (time.time() - step_start)
            if time_until_next > 0:
                time.sleep(time_until_next)

    node.destroy_node()
    rclpy.shutdown()

if __name__ == '__main__':
    main()

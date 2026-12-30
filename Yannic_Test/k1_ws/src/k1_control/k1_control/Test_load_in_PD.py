import os
import time
import threading
import mujoco
import mujoco.viewer
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import JointState
from std_msgs.msg import Float64MultiArray
from ament_index_python.packages import get_package_share_directory

class K1MujocoNode(Node):
    def __init__(self):
        super().__init__('k1_mujoco_node')

        pkg_share = get_package_share_directory('k1_control')
        xml_path = os.path.join(pkg_share, 'models', 'K1_22dof.xml')

        self.model = mujoco.MjModel.from_xml_path(xml_path)
        self.data = mujoco.MjData(self.model)

        self.joint_pub = self.create_publisher(JointState, '/joint_states', 10)
        self.cmd_sub = self.create_subscription(
            Float64MultiArray, '/joint_commands', self.cmd_callback, 10
        )

        self.target_ctrl = [0.0] * self.model.nu
        self.get_logger().info(f'K1 geladen! Anzahl Motoren (Actuators): {self.model.nu}')

    def cmd_callback(self, msg):
        for i in range(min(len(msg.data), self.model.nu)):
            self.target_ctrl[i] = msg.data[i]

    def publish_joints(self):
        msg = JointState()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.name = [
            mujoco.mj_id2name(self.model, mujoco.mjtObj.mjOBJ_JOINT, i) or f'joint_{i}'
            for i in range(self.model.njnt)
        ]
        msg.position = [float(q) for q in self.data.qpos[:len(msg.name)]]
        self.joint_pub.publish(msg)

    def compute_torques(self, kp=60.0, kd=2.0):
        torques = []
        for i in range(self.model.nu):
            current_pos = self.data.qpos[7 + i]
            current_vel = self.data.qvel[6 + i]

            pos_error = self.target_ctrl[i] - current_pos
            vel_error = 0.0 - current_vel

            torque = kp * pos_error + kd * vel_error
            torques.append(torque)
        return torques

def main(args=None):
    rclpy.init(args=args)
    node = K1MujocoNode()

    spin_thread = threading.Thread(target=rclpy.spin, args=(node,), daemon=True)
    spin_thread.start()

    with mujoco.viewer.launch_passive(node.model, node.data) as viewer:
        step = 0
        while viewer.is_running() and rclpy.ok():
            step_start = time.time()

            torques = node.compute_torques()
            for i in range(node.model.nu):
                node.data.ctrl[i] = torques[i]

            mujoco.mj_step(node.model, node.data)
            viewer.sync()

            step += 1
            if step % 10 == 0:
                node.publish_joints()

            time_until_next = node.model.opt.timestep - (time.time() - step_start)
            if time_until_next > 0:
                time.sleep(time_until_next)

    node.destroy_node()
    rclpy.shutdown()

if __name__ == '__main__':
    main()

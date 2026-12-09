Dateien:
Meshes aus dem Projekt im ordern: meshes
K1_dof: von Booster
K1_gazebo: erstellt mit:

sed 's|filename="meshes/|filename="file:///mnt/c/Users/Yannic/Desktop/R2K-HSL/Yannic_Test/meshes/|g' K1_22dof.urdf > K1_gazebo.urdf

für meinen eigenen Linux Pfad nicht mehr relativ.


Welt erstellen:
$ ros2 launch ros_gz_sim gz_sim.launch.py gz_args:="empty.sdf --render-engine ogre"

Roboter Spawnen:

Headshake Terminal Version:
T1:
source /opt/ros/humble/setup.bash
cd /mnt/c/Users/Yannic/Desktop/R2K-HSL/Yannic_Test
ros2 run robot_state_publisher robot_state_publisher K1_control.urdf

T2:
source /opt/ros/humble/setup.bash
ros2 launch ros_gz_sim gz_sim.launch.py gz_args:="empty.sdf --render-engine ogre"

T3:
source /opt/ros/humble/setup.bash
ros2 run ros_gz_sim create -name K1 -topic /robot_description

press Play

ros2 control load_controller --set-state active joint_state_broadcaster
ros2 control load_controller --set-state active position_controller

Controler gestartet jetzt headshken

ros2 topic pub --once /position_controller/joint_trajectory trajectory_msgs/msg/JointTrajectory "{
  joint_names: ['aahead_yaw_joint'],
  points: [
    {positions: [0.8], time_from_start: {sec: 1, nanosec: 0}},
    {positions: [-0.8], time_from_start: {sec: 2, nanosec: 0}},
    {positions: [0.8], time_from_start: {sec: 3, nanosec: 0}},
    {positions: [0.0], time_from_start: {sec: 4, nanosec: 0}}
  ]
}"



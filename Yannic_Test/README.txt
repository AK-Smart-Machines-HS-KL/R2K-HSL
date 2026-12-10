Dateien:
Meshes aus dem Projekt im ordern: meshes
K1_dof: von Booster
K1_gazebo: erstellt mit:

sed 's|filename="meshes/|filename="file:///mnt/c/Users/Yannic/Desktop/R2K-HSL/Yannic_Test/meshes/|g' K1_22dof.urdf > K1_gazebo.urdf

für meinen eigenen Linux Pfad nicht mehr relativ.


Headshake Terminal Version:
Vorher: Altlasten killen
pkill -9 -f "ign gazebo"
pkill -9 -f robot_state_publisher
pkill -9 -f parameter_bridge
pkill -9 -f "gz_ros2_control"
Ein stehengebliebener ign gazebo oder robot_state_publisher von einem Fehlversuch ist die häufigste Ursache für „geht nicht".

T1 — robot_state_publisher (muss VOR dem Spawn laufen)
source /opt/ros/humble/setup.bash
cd /mnt/c/Users/Yannic/Desktop/R2K-HSL/Yannic_Test
ros2 run robot_state_publisher robot_state_publisher K1_control.urdf
Warum zwingend vorher: gz_ros2_control 0.7.21 holt sich das URDF aus dem Parameter robot_description von robot_state_publisher — nicht aus dem gespawnten Modell (bei mir im Log: „gz_ros2_control plugin is waiting for model URDF in parameter [robot_description]“). Ohne T1 entsteht kein controller_manager, und alle ros2 control-Befehle hängen bei „waiting for service“.

Kontrollpunkt:

ros2 param get /robot_state_publisher robot_description
→ muss den URDF-XML-String ausgeben.

T2 — Gazebo starten (mit -r, sonst musst du Play drücken)
source /opt/ros/humble/setup.bash
ros2 launch ros_gz_sim gz_sim.launch.py gz_args:="-r empty.sdf --render-engine ogre"
Deine README-Variante ohne -r startet pausiert. Getestet: eine während der Pause publizierte Trajektorie läuft nach Play korrekt ab — aber wenn du Play nie drückst, passiert exakt nichts. -r nimmt dir das Risiko.

Kontrollpunkt: Uhr im Gazebo-GUI läuft hoch (nicht 0.000).

T3 — Roboter spawnen
source /opt/ros/humble/setup.bash
ros2 run ros_gz_sim create -name K1 -topic /robot_description
Erwartete Ausgabe: Requested creation of entity. / OK creation of entity.

T4 — Controller aktivieren und prüfen
source /opt/ros/humble/setup.bash
ros2 control load_controller --set-state active joint_state_broadcaster
ros2 control load_controller --set-state active position_controller
Kontrollpunkt (der wichtigste Schritt):

ros2 control list_controllers
joint_state_broadcaster ... active
position_controller     ... active
Zweiter Kontrollpunkt — Empfänger vorhanden?

ros2 topic info /position_controller/joint_trajectory
Subscription count: 1
Steht dort 0, ist der Controller nicht active — dann hängt dein shake_head_gazebo genau in while self.pub.get_subscription_count() == 0 und meldet „Warte auf Verbindung zum position_controller…“ für immer. Das ist der häufigste „geht nicht“-Fall.

T5 — Shake senden
Variante A (Terminal, wie README):

ros2 topic pub --once /position_controller/joint_trajectory trajectory_msgs/msg/JointTrajectory "{
  joint_names: ['aahead_yaw_joint'],
  points: [
    {positions: [0.8],  time_from_start: {sec: 1, nanosec: 0}},
    {positions: [-0.8], time_from_start: {sec: 2, nanosec: 0}},
    {positions: [0.8],  time_from_start: {sec: 3, nanosec: 0}},
    {positions: [0.0],  time_from_start: {sec: 4, nanosec: 0}}
  ]
}"


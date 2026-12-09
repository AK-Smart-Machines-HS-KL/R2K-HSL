import os
import sys
from launch import LaunchDescription, LaunchService
from launch.actions import IncludeLaunchDescription, RegisterEventHandler
from launch.event_handlers import OnProcessExit
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch_ros.actions import Node
from ament_index_python.packages import get_package_share_directory

def generate_launch_description():
    work_dir = '/mnt/c/Users/Yannic/Desktop/R2K-HSL/Yannic_Test'
    urdf_file = os.path.join(work_dir, 'K1_control.urdf')

    with open(urdf_file, 'r') as f:
        robot_desc = f.read()

    # 1. Gazebo starten (direkt im Play-Modus durch '-r' und mit Ogre1)
    gazebo = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(get_package_share_directory('ros_gz_sim'), 'launch', 'gz_sim.launch.py')
        ),
        launch_arguments={'gz_args': '-r empty.sdf --render-engine ogre'}.items()
    )

    # 2. Robot State Publisher
    rsp = Node(
        package='robot_state_publisher',
        executable='robot_state_publisher',
        parameters=[{'robot_description': robot_desc, 'use_sim_time': True}],
        output='screen'
    )

    # 3. Roboter spawnen
    spawn = Node(
        package='ros_gz_sim',
        executable='create',
        arguments=['-name', 'K1', '-topic', 'robot_description'],
        output='screen'
    )

    # 4. Controller aktivieren, sobald der Roboter gespawnt wurde
    load_jsb = Node(
        package='controller_manager',
        executable='spawner',
        arguments=['joint_state_broadcaster'],
        output='screen'
    )

    load_pos = Node(
        package='controller_manager',
        executable='spawner',
        arguments=['position_controller'],
        output='screen'
    )

    return LaunchDescription([
        gazebo,
        rsp,
        spawn,
        RegisterEventHandler(
            event_handler=OnProcessExit(
                target_action=spawn,
                on_exit=[load_jsb, load_pos]
            )
        )
    ])

if __name__ == '__main__':
    ls = LaunchService()
    ls.include_launch_description(generate_launch_description())
    sys.exit(ls.run())

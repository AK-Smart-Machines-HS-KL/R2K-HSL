import os
from glob import glob
from setuptools import find_packages, setup

package_name = 'k1_control'

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        (os.path.join('share', package_name, 'models'), glob('models/*.xml') + glob('models/*.urdf')),
        (os.path.join('share', package_name, 'models', 'meshes'), glob('models/meshes/*')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='yannic',
    maintainer_email='yannic@todo.todo',
    description='Booster K1 MuJoCo ROS2 Control',
    license='Apache-2.0',
    entry_points={
        'console_scripts': [
            'k1_sim = k1_control.k1_sim_node:main',
            'k1_test = k1_control.Test_load_in_PD:main',
            'k1_dance = k1_control.k1_dance_node:main',
        ],
    },
)

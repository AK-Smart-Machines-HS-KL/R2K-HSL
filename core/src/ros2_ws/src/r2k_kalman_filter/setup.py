from setuptools import find_packages, setup


package_name = 'r2k_kalman_filter'

setup(
    name=package_name,
    version='0.1.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        (
            'share/ament_index/resource_index/packages',
            ['resource/' + package_name],
        ),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=[
        'setuptools',
        'numpy<2.0.0',
        'scipy',
        'filterpy==1.4.5',
    ],
    extras_require={
        'test': ['pytest==7.4.4'],
    },
    zip_safe=True,
    maintainer='Maurice Giesen',
    maintainer_email='magi0008@stud.hs-kl.de',
    description='Kalman filtering and tracking library for moving objects.',
    license='TODO: License declaration',
)

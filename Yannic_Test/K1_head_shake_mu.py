import time
import numpy as np
import mujoco
import mujoco.viewer

# URDF direkt über deinen Pfad laden
urdf_path = "/mnt/c/Users/Yannic/Desktop/R2K-HSL/Yannic_Test/K1_22dofmu.urdf"
model = mujoco.MjModel.from_xml_path(urdf_path)
data = mujoco.MjData(model)

# Gelenk-ID und Index für aahead_yaw_joint holen
joint_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, "aahead_yaw_joint")
qpos_addr = model.jnt_qposadr[joint_id]

with mujoco.viewer.launch_passive(model, data) as viewer:
    start_time = time.time()
    while viewer.is_running():
        step_start = time.time()
        t = time.time() - start_time

        # Kopf schütteln innerhalb der URDF-Limits (-1.012 bis +1.012 rad)
        data.qpos[qpos_addr] = 0.8 * np.sin(3.0 * t)

        mujoco.mj_forward(model, data)
        viewer.sync()

        time_until_next_step = model.opt.timestep - (time.time() - step_start)
        if time_until_next_step > 0:
            time.sleep(time_until_next_step)

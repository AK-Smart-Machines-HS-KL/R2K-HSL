# Utils Scripts

Helper scripts for building, deploying, recording, and replaying camera data on the K1 robot.

## Files

| File | Description |
|---|---|
| `bag_to_video.py` | Exports `/boostercamera/head/rgb` from a named recording to `<name>_rgb.mp4` inside the recording's subfolder. Usage: `python3 scripts/bag_to_video.py <name>` (add `--fps <rate>` to override the frame rate computed from bag timestamps). Decodes NV12 directly — no ROS environment, no sourcing, no ffmpeg needed (pure sqlite3 + OpenCV). |
| `build_vision.sh` | Clean rebuild of vision + interface packages on the dev machine. Symlinks msg packages from `core/src/ros2_ws/src/` into `utils/`, then runs `colcon build --packages-select vision_interface booster_interface booster_msgs vision`. Accepts extra colcon args (e.g. `./build_vision.sh --cmake-args -DBUILD_CALIBRATION=ON`). |
| `deploy_vision.sh` | Deploys the vision node + `vision_interface` msg package to a K1 robot. Copies source + model engines via rsync, then builds on-robot via colcon (sourcing vendor SDK from `/opt/booster/`). No auto-start — run `ros2 launch vision launch.py` manually after deploy. Usage: `./deploy_vision.sh <Robot_IP> [Robot_User]`. |
| `n12_converter.py` | ROS 2 node that subscribes to `/boostercamera/head/rgb` (NV12 encoding), converts to `rgb8` via OpenCV, and publishes on `/boostercamera/head/rgb_converted`. Needed because `rqt_image_view` cannot display NV12-encoded images directly. |
| `record_vision.py` | Records `/boostercamera/head/rgb`, `/boostercamera/head/depth`, `/boostercamera/head/rgb/camera_info`, and `/head_pose` (head pose consumed by the vision node for pose estimation) to a named ros2 bag in a subfolder of `booster_camera_recording/`. Usage: `python3 scripts/record_vision.py --name <recording_name> --duration <seconds>` — without `--name`, a timestamp-based name (`rec_YYYYMMDD_HHMMSS`) is used; without `--duration`, the recording is 15 seconds. Warns and exits if the name already exists. Sends SIGINT for clean bag closure. Disk usage: ~17.5 MB/s at ~20 fps (≈1 GB per minute). Edit the `DEFAULT_DURATION_S` constant at the top of the file to change the default duration. |
| `booster_camera_recording/` | Parent folder holding one subfolder per named recording (created by `record_vision.py --name <name>`). Gitignored (large binaries) — record fresh bags as needed. `booster_camera_recording/legacy_sample/` is an old sample bag (14.3s, 879 messages, ~250MB, 293 messages per topic, sqlite3 storage) recorded before `/head_pose` was added to the topic list — it contains no head pose messages. |

## Replaying a Ros2 Bag and Viewing in rqt_image_view

The K1 head camera publishes images in NV12 encoding, which `rqt_image_view` cannot display directly. The `n12_converter.py` node bridges this by converting NV12 to `rgb8` on a separate topic.

### Prerequisites

```bash
# Install rqt_image_view if not present
sudo apt install ros-humble-rqt-image-view

# Install cv_bridge if not present
sudo apt install ros-humble-cv-bridge
```

### Steps

**Terminal 1 — Start the NV12 converter:**

```bash
source /opt/ros/humble/setup.bash
cd ~/Workspace/R2K-HSL/utils
python3 scripts/n12_converter.py
```

This subscribes to `/boostercamera/head/rgb` (NV12) and publishes `/boostercamera/head/rgb_converted` (rgb8). Start it first so it is ready to receive frames when the bag plays.

**Terminal 2 — Open the image viewer:**

```bash
source /opt/ros/humble/setup.bash
ros2 run rqt_image_view rqt_image_view
```

In the rqt_image_view GUI, select `/boostercamera/head/rgb_converted` from the topic dropdown at the top. The raw `/boostercamera/head/rgb` topic will also appear but will display as a corrupted/garbled image because rqt_image_view does not decode NV12.

**Terminal 3 — Play the bag:**

```bash
source /opt/ros/humble/setup.bash
cd ~/Workspace/R2K-HSL/utils
ros2 bag play scripts/booster_camera_recording/legacy_sample
```

The recorded frames appear in rqt_image_view in real time. Starting the converter and viewer first ensures you see the full recording from the first frame onward.

Add `--clock` if you want the replayed timestamps to drive `use_sim_time`:

```bash
ros2 bag play scripts/booster_camera_recording/legacy_sample --clock
```

Each recording made with `record_vision.py --name <name>` is stored in its own subfolder — play it back with `ros2 bag play scripts/booster_camera_recording/<name>`.

### Optional — Verify Camera Info

In a fourth terminal:

```bash
ros2 topic echo /boostercamera/head/rgb/camera_info
```

This confirms the `CameraInfo` messages are replaying correctly (intrinsics, distortion model, image dimensions).

### Optional — Replay into the Vision Node

To feed the replayed bag data into the vision node as if it were live camera input:

```bash
# Terminal 1: play bag with sim clock
ros2 bag play scripts/booster_camera_recording/legacy_sample --clock

# Terminal 2: launch vision in sim mode
source ~/Workspace/R2K-HSL/utils/install/setup.bash
ros2 launch vision launch.py sim:=true
```

The vision node subscribes to the same `/boostercamera/head/*` topics and will process the replayed frames. Fresh bags recorded with `record_vision.py` also contain `/head_pose`, so the vision node gets correct head pose during replay. (The legacy sample bag predates this change and has no `/head_pose` messages — replaying it still yields stale/zero head pose; record a fresh bag on the K1.)

## Converting a Recording to a Video File

`bag_to_video.py` exports the RGB stream of a named recording to an mp4 video file — no `ros2 bag play`, no NV12 converter, no ROS environment needed (it reads the bag's sqlite3 storage directly):

```bash
cd ~/Workspace/R2K-HSL/utils
python3 scripts/bag_to_video.py <name>
```

This writes `scripts/booster_camera_recording/<name>/<name>_rgb.mp4`. The NV12 frames are decoded to standard color and encoded as mp4; the frame rate is computed from the bag's message timestamps and can be overridden with `--fps <rate>`. Only `/boostercamera/head/rgb` is exported — depth and `/head_pose` are not part of the video.
import argparse
import re
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent / "booster_camera_recording"
DEFAULT_DURATION_S = 15
VALID_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

TOPICS = [
    "/boostercamera/head/rgb",
    "/boostercamera/head/depth",
    "/boostercamera/head/rgb/camera_info",
    "/head_pose"
]

def existing_recordings():
    if not BASE_DIR.is_dir():
        return []
    return sorted(p.name for p in BASE_DIR.iterdir() if p.is_dir())

def record_topics_for_duration(name, duration):
    output = BASE_DIR / name
    if output.exists():
        print(f"WARNING: recording '{name}' already exists at '{output}'.",
              file=sys.stderr)
        others = [r for r in existing_recordings() if r != name]
        if others:
            print("Existing recordings: " + ", ".join(others), file=sys.stderr)
        print("Pick a different name with --name.", file=sys.stderr)
        sys.exit(1)

    BASE_DIR.mkdir(parents=True, exist_ok=True)
    cmd = ["ros2", "bag", "record", "-o", str(output)] + TOPICS

    print(f"Starting ROS 2 bag recording '{name}' for {duration} seconds...")
    print(f"Command: {' '.join(cmd)}")

    process = subprocess.Popen(cmd)

    try:
        time.sleep(duration)
    except KeyboardInterrupt:
        print(f"\nRecording '{name}' interrupted by user early.")
    finally:
        print("\nTime's up! Stopping recording gracefully...")
        # Send SIGINT (Ctrl+C equivalent) so the bag file closes cleanly without corruption
        process.send_signal(signal.SIGINT)
        process.wait()
        print(f"Recording complete. Saved to: {output}")

def main():
    parser = argparse.ArgumentParser(
        description="Record K1 head camera topics and /head_pose to a named ros2 bag.")
    parser.add_argument(
        "--name",
        default=f"rec_{datetime.now():%Y%m%d_%H%M%S}",
        help="Recording name (becomes a subfolder of booster_camera_recording/). "
             "Default: timestamp-based name rec_YYYYMMDD_HHMMSS.")
    parser.add_argument(
        "--duration",
        type=float,
        default=DEFAULT_DURATION_S,
        metavar="SECONDS",
        help="Recording length in seconds. Default: 15.")
    args = parser.parse_args()

    if not VALID_NAME.match(args.name):
        sys.exit(f"ERROR: invalid recording name '{args.name}'. "
                 "Allowed: letters, digits, '.', '_', '-' (must start with a letter or digit).")

    if args.duration <= 0:
        sys.exit(f"ERROR: duration must be > 0 seconds (got {args.duration}).")

    record_topics_for_duration(args.name, args.duration)

if __name__ == "__main__":
    main()

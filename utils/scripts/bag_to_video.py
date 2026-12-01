import argparse
import math
import re
import sqlite3
import sys
from pathlib import Path

import cv2
import numpy as np

BASE_DIR = Path(__file__).resolve().parent / "booster_camera_recording"
RGB_TOPIC = "/boostercamera/head/rgb"
VALID_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
FALLBACK_FPS = 20.0
MIN_FPS = 1.0
MAX_FPS = 60.0
PROGRESS_EVERY = 50
MP4_FOURCC = "mp4v"

def ceil4(n):
    return n + ((4 - n % 4) % 4)

def existing_recordings():
    if not BASE_DIR.is_dir():
        return []
    return sorted(p.name for p in BASE_DIR.iterdir() if p.is_dir())

def read_u32(buf, offset):
    return int.from_bytes(buf[offset:offset + 4], "little")

def parse_image_cdr(blob):
    if len(blob) < 72 or blob[0:2] != b"\x00\x01":
        sys.exit("ERROR: unexpected CDR encapsulation header — "
                 "not a little-endian sensor_msgs/Image payload.")
    frame_id_len = read_u32(blob, 12)
    h_off = ceil4(16 + frame_id_len)
    height = read_u32(blob, h_off)
    width = read_u32(blob, h_off + 4)
    enc_len = read_u32(blob, h_off + 8)
    encoding = bytes(blob[h_off + 12:h_off + 12 + enc_len]).rstrip(b"\x00").decode(
        errors="replace")
    bigendian_off = h_off + 12 + enc_len
    step_off = ceil4(bigendian_off + 1)
    step = read_u32(blob, step_off)
    data_len = read_u32(blob, step_off + 4)
    data_start = step_off + 8
    if data_start + data_len > len(blob):
        sys.exit(f"ERROR: CDR data_len {data_len} exceeds blob size {len(blob)} "
                 f"({width}x{height} {encoding}).")
    data = bytes(blob[data_start:data_start + data_len])
    return height, width, encoding, step, data

def decode_to_bgr(height, width, encoding, data):
    enc = encoding.lower()
    if enc == "nv12":
        if len(data) != width * height * 3 // 2:
            sys.exit(f"ERROR: nv12 buffer is {len(data)} bytes, expected "
                     f"{width * height * 3 // 2} for {width}x{height}.")
        yuv = np.frombuffer(data, np.uint8).reshape(height * 3 // 2, width)
        return cv2.cvtColor(yuv, cv2.COLOR_YUV2BGR_NV12)
    if enc == "rgb8":
        if len(data) != width * height * 3:
            sys.exit(f"ERROR: rgb8 buffer is {len(data)} bytes, expected "
                     f"{width * height * 3} for {width}x{height}.")
        img = np.frombuffer(data, np.uint8).reshape(height, width, 3)
        return cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
    if enc == "bgr8":
        if len(data) != width * height * 3:
            sys.exit(f"ERROR: bgr8 buffer is {len(data)} bytes, expected "
                     f"{width * height * 3} for {width}x{height}.")
        return np.frombuffer(data, np.uint8).reshape(height, width, 3)
    sys.exit(f"ERROR: unsupported image encoding '{encoding}'. "
             "Supported: nv12, rgb8, bgr8.")

def topic_rows(db_path, query, params=()):
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        topic_row = con.execute("SELECT id FROM topics WHERE name=?",
                                (RGB_TOPIC,)).fetchone()
        if topic_row is None:
            available = [r[0] for r in con.execute("SELECT name FROM topics")]
            sys.exit(f"ERROR: topic '{RGB_TOPIC}' not found in '{db_path}'. "
                     "Topics in bag: " + ", ".join(available))
        return topic_row[0], list(con.execute(query, (topic_row[0],) + params))
    finally:
        con.close()

def bag_timestamps(db_files):
    timestamps = []
    for db_path in db_files:
        _, rows = topic_rows(db_path,
            "SELECT timestamp FROM messages WHERE topic_id=? ORDER BY timestamp")
        timestamps.extend(r[0] for r in rows)
    return timestamps

def compute_fps(timestamps, override):
    if override is not None:
        return override
    if len(timestamps) < 2:
        return FALLBACK_FPS
    span_s = (timestamps[-1] - timestamps[0]) / 1e9
    if span_s <= 0:
        return FALLBACK_FPS
    fps = (len(timestamps) - 1) / span_s
    if not math.isfinite(fps) or fps <= 0:
        return FALLBACK_FPS
    return min(max(fps, MIN_FPS), MAX_FPS)

def export_video(name, fps_override):
    bag_dir = BASE_DIR / name
    if not bag_dir.is_dir():
        recordings = existing_recordings()
        hint = (" Existing recordings: " + ", ".join(recordings)) if recordings else ""
        sys.exit(f"ERROR: recording '{name}' not found at '{bag_dir}'.{hint}")
    if not (bag_dir / "metadata.yaml").is_file():
        sys.exit(f"ERROR: '{bag_dir}/metadata.yaml' missing — "
                 "not a ros2 bag directory.")
    db_files = sorted(bag_dir.glob("*.db3"))
    if not db_files:
        sys.exit(f"ERROR: no .db3 file found in '{bag_dir}'.")

    timestamps = bag_timestamps(db_files)
    if not timestamps:
        sys.exit(f"ERROR: no messages on '{RGB_TOPIC}' in recording '{name}'.")
    fps = compute_fps(timestamps, fps_override)

    output = bag_dir / f"{name}_rgb.mp4"
    print(f"Recording '{name}': {len(timestamps)} frames, "
          f"{(timestamps[-1] - timestamps[0]) / 1e9:.2f}s span, writing at {fps:.2f} fps")

    writer = None
    written = 0
    for db_path in db_files:
        _, rows = topic_rows(db_path,
            "SELECT data FROM messages WHERE topic_id=? ORDER BY timestamp")
        for (blob,) in rows:
            height, width, encoding, _, data = parse_image_cdr(blob)
            frame = decode_to_bgr(height, width, encoding, data)
            if writer is None:
                writer = cv2.VideoWriter(str(output),
                                         cv2.VideoWriter_fourcc(*MP4_FOURCC),
                                         fps, (width, height))
                if not writer.isOpened():
                    sys.exit(f"ERROR: could not open '{output}' for writing "
                             f"(fourcc '{MP4_FOURCC}').")
            writer.write(frame)
            written += 1
            if written % PROGRESS_EVERY == 0:
                print(f"  {written}/{len(timestamps)} frames...")
    if writer is not None:
        writer.release()

    size_mb = output.stat().st_size / (1024 * 1024)
    print(f"Done: {written} frames -> {output} ({size_mb:.1f} MB)")

def main():
    parser = argparse.ArgumentParser(
        description="Export /boostercamera/head/rgb from a named recording "
                    "under booster_camera_recording/ to an mp4 video file. "
                    "No ROS environment required.")
    parser.add_argument("name",
                        help="Recording name (subfolder of booster_camera_recording/).")
    parser.add_argument("--fps", type=float, default=None,
                        help="Override output frame rate "
                             "(default: computed from bag timestamps).")
    args = parser.parse_args()

    if not VALID_NAME.match(args.name):
        sys.exit(f"ERROR: invalid recording name '{args.name}'. "
                 "Allowed: letters, digits, '.', '_', '-' (must start with a letter or digit).")

    export_video(args.name, args.fps)

if __name__ == "__main__":
    main()

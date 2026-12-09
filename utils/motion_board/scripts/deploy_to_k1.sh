#!/bin/bash
# deploy_to_k1.sh — rsync the motion board to the K1 onboard computer.
# Usage: ./deploy_to_k1.sh [target]   (default target: Kev1n:~/Workspace/motion_board)
set -euo pipefail

TARGET="${1:-Kev1n:~/Workspace/motion_board}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"

if ! command -v rsync >/dev/null 2>&1; then
    echo "rsync not found — falling back to scp"
    scp -r "$HERE/backend" "$HERE/gui" "$HERE/policies" "$HERE/scripts" "$TARGET" || true
    exit 0
fi

rsync -av \
    --exclude 'logs/' \
    --exclude '__pycache__/' \
    --exclude '.pytest_cache/' \
    --exclude 'events.out.tfevents.*' \
    --exclude 'model_*.pt' \
    "$HERE/" "$TARGET/"
echo "deployed to $TARGET"
echo "on the K1:"
echo "  source /opt/booster/BoosterRos2/install/local_setup.bash"
echo "  source /opt/booster/BoosterRos2Interface/install/setup.bash"
echo "  python3 ~/motion_board/backend/board_node.py --stand-secured"

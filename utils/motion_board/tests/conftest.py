import os
import sys

BOARD_ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), ".."))
if BOARD_ROOT not in sys.path:
    sys.path.insert(0, BOARD_ROOT)

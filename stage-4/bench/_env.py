"""Path setup shared by the bench scripts.

`EXPOSURE_TEST_DIR` points at the stage-1 simulator directory (holds `world_1.py`, `held.py`);
default: the organizers' checkout next to this repository's parent."""
import os
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
STAGE = HERE.parent
TEST_DIR = os.environ.get("EXPOSURE_TEST_DIR") or str(
    pathlib.Path.home() / "starfield-buildathon-2026/challenges/exposure/test")
for p in (str(STAGE), str(HERE), TEST_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

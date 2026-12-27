"""RoverOps missions as an OpenEnv environment."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# The mission runner is plain Python in eval/. It is used from there and not copied.
sys.path.insert(0, str(ROOT / "eval"))

from .client import RoverEnv
from .models import RoverAction, RoverObservation, RoverState

__all__ = ["ROOT", "RoverAction", "RoverEnv", "RoverObservation", "RoverState"]

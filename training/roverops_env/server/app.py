"""The server. ROVEROPS_MISSIONS names a folder of training missions.

PYTHONPATH=training ROVEROPS_MISSIONS=... uvicorn roverops_env.server.app:app --port 8000
"""

import os
from pathlib import Path

from openenv.core.env_server.http_server import create_app

from ..models import RoverAction, RoverObservation, RoverState
from .environment import RoverEnvironment


def environment() -> RoverEnvironment:
    return RoverEnvironment(Path(os.environ["ROVEROPS_MISSIONS"]))


app = create_app(
    environment,
    RoverAction,
    RoverObservation,
    env_name="roverops",
    # Sessions close a moment after they end, so leave room beyond the training batch.
    max_concurrent_envs=int(os.environ.get("MAX_CONCURRENT_ENVS", "96")),
    state_cls=RoverState,
)

"""The client side of the environment."""

from typing import Any

from openenv.core import EnvClient
from openenv.core.client_types import StepResult

from .models import RoverAction, RoverObservation, RoverState


class RoverEnv(EnvClient[RoverAction, RoverObservation, RoverState]):
    """Talks to a running server. Each client flies its own mission.

    with RoverEnv(base_url="http://localhost:8000").sync() as env:
        brief = env.reset(seed=7).observation.line
        env.step(RoverAction(kind="finish", visited=[])).reward
    """

    def _step_payload(self, action: RoverAction) -> dict[str, Any]:
        return action.model_dump(exclude={"metadata"})

    def _parse_result(self, payload: dict[str, Any]) -> StepResult[RoverObservation]:
        observation = RoverObservation(
            **{
                **payload.get("observation", {}),
                "done": payload.get("done", False),
                "reward": payload.get("reward"),
                "metadata": payload.get("metadata") or {},
            }
        )
        return StepResult(observation=observation, reward=observation.reward, done=observation.done)

    def _parse_state(self, payload: dict[str, Any]) -> RoverState:
        return RoverState(**payload)

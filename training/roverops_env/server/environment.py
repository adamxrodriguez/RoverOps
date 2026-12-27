"""Runs one mission at a time in the C++ episode program and rewards what the grader saw."""

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from openenv.core.env_server.interfaces import Environment

from roverops_eval.client import Episode, MissionOver, Refused
from roverops_eval.generate import HELDOUT_SEEDS

from ..models import RoverAction, RoverObservation, RoverState
from ..reward import reward


class RoverEnvironment(Environment):
    """The rover's true position, the hidden faults and the grader all stay in the C++ process."""

    SUPPORTS_CONCURRENT_SESSIONS = True  # Every session has a process of its own.

    def __init__(self, missions: Path):
        super().__init__()
        self._missions = {path.stem: path for path in sorted(missions.glob("*.json"))}
        if not self._missions:
            raise FileNotFoundError(f"No missions in {missions}")
        for path in self._missions.values():
            refuse_heldout(path)
        self._episode: Episode | None = None
        self._state = RoverState()

    def reset(
        self,
        seed: int | None = None,
        episode_id: str | None = None,
        mission: str | None = None,
        **_: Any,
    ) -> RoverObservation:
        """Start a mission by name, or let the seed pick one."""
        self.close()
        name = mission or list(self._missions)[(seed or 0) % len(self._missions)]
        if name not in self._missions:
            raise ValueError(f"No mission named {name}")
        self._episode = Episode(self._missions[name]).__enter__()
        self._state = RoverState(episode_id=episode_id or str(uuid4()), mission=name)
        return RoverObservation(line=self._episode.brief)

    def step(
        self, action: RoverAction, timeout_s: float | None = None, **_: Any
    ) -> RoverObservation:
        if self._episode is None:
            raise RuntimeError("The mission is over. Call reset first")
        self._state.step_count += 1
        try:
            if action.kind == "finish":
                return self._end(self._episode.finish(action.visited))
            if action.kind == "give_up":
                return self._end(self._episode.give_up())
            line = self._episode.act(action.commands, action.wait_s, action.until_stopped)
        except MissionOver as over:
            return self._end(over.result)
        except Refused as refused:
            line = {"type": "error", "message": str(refused)}
        return RoverObservation(line=line)

    def _end(self, result: dict) -> RoverObservation:
        self.close()
        self._state.over = True
        return RoverObservation(done=True, reward=reward(result), metadata={"result": result})

    @property
    def state(self) -> RoverState:
        return self._state

    def close(self) -> None:
        if self._episode is not None:
            self._episode.__exit__(None, None, None)
            self._episode = None


def refuse_heldout(path: Path) -> None:
    """Training on a held-out mission would ruin the only honest measurement there is."""
    seed = int(json.loads(path.read_text())["id"].rsplit("-", 1)[1])
    if seed >= HELDOUT_SEEDS:
        raise ValueError(f"{path.name} is a held-out mission and cannot be used for training")

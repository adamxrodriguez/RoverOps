"""What goes to the environment and what comes back.

These wrap the JSON lines of the episode program without changing them, so a model in training
sees what every other pilot sees and nothing more.
"""

from typing import Any, Literal

from openenv.core.env_server.types import Action, Observation, State
from pydantic import Field


class RoverAction(Action):
    """One turn: send commands and wait, file the final report, or give up without one."""

    kind: Literal["act", "finish", "give_up"] = "act"
    # The episode program checks these, so a mistake costs a turn here as it does anywhere else.
    commands: list[dict[str, Any]] = Field(default_factory=list)
    wait_s: float = 0
    until_stopped: bool = False
    visited: list[str] = Field(default_factory=list, description="For finish: the report")


class RoverObservation(Observation):
    """`line` is the brief after a reset, then one observation or error per action.

    When the mission is over, `line` is empty, `reward` is set, and the grader's result is in
    `metadata`. The result says what really happened, so it must never be shown to the model.
    """

    line: dict[str, Any] = Field(default_factory=dict)


class RoverState(State):
    """Which mission is being flown. Nothing here depends on the hidden truth."""

    mission: str = ""
    over: bool = False

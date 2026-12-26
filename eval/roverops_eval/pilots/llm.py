"""A large language model at the controls. It sees the same lines as every other pilot."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..claude import VERSION, ApiError, Claude
from ..client import Episode, MissionOver, Refused

PROMPT = Path(__file__).with_name("llm_prompt.md").read_text()
MAX_TOKENS = 16_000  # For one reply, thinking included.
NUDGES = 2  # How many times in a mission to point out that no tool was called.
NUDGE = "Nothing was sent to the rover. Each reply must call act or finish."


def _object(**properties: dict) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


TOOLS = [
    {
        "name": "act",
        "description": "Send commands to the rover, then let time pass. Costs one turn.",
        "strict": True,
        "input_schema": _object(
            commands={
                "type": "array",
                "items": {
                    "anyOf": [
                        _object(
                            command={"type": "string", "enum": ["set_waypoint"]},
                            x_m={"type": "number"},
                            y_m={"type": "number"},
                        ),
                        _object(
                            command={"type": "string", "enum": ["set_velocity"]},
                            velocity_mps={"type": "number"},
                        ),
                        _object(
                            command={
                                "type": "string",
                                "enum": [
                                    "start",
                                    "pause",
                                    "resume",
                                    "emergency_stop",
                                    "return_home",
                                    "localize",
                                ],
                            },
                        ),
                    ]
                },
            },
            wait_s={"type": "number"},
            until_stopped={"type": "boolean"},
        ),
    },
    {
        "name": "finish",
        "description": "End the mission and report the ids of the sites the rover visited.",
        "strict": True,
        "input_schema": _object(visited={"type": "array", "items": {"type": "string"}}),
    },
]


class Llm:
    """Flies one mission. Make a new one for each.

    The conversation only ever grows, and the model's replies go back to it exactly as they came.
    A reply that cannot be used ends the mission as a failure. It is never asked for again.
    """

    version = "1"
    structured_updates = False

    def __init__(self, claude: Claude, model: str, effort: str = "medium"):
        self.name = model
        self.claude = claude
        self.setup = {
            "model": model,
            "max_tokens": MAX_TOKENS,
            "system": PROMPT,
            "tools": TOOLS,
            "tool_choice": {"type": "auto", "disable_parallel_tool_use": True},
            "thinking": {"type": "adaptive", "display": "summarized"},
            "output_config": {"effort": effort},
            "cache_control": {"type": "ephemeral"},
        }
        self.messages: list[dict] = []
        self.calls: list[dict] = []

    def setup_sha256(self) -> str:
        """Changes if the prompt, the tools or any setting does."""
        everything = json.dumps([self.setup, NUDGE, NUDGES], sort_keys=True)
        return hashlib.sha256(everything.encode()).hexdigest()

    def record(self) -> dict:
        """Everything said to the model and everything it said back.

        Request number i was `setup` plus the first `calls[i]["messages_sent"]` of `messages`, and
        the message after those is its reply. That is enough to rebuild every request exactly.
        """
        return {
            "endpoint": self.claude.address,
            "api_version": VERSION,
            "setup_sha256": self.setup_sha256(),
            "setup": self.setup,
            "cost_usd": round(sum(call["cost_usd"] for call in self.calls), 6),
            "calls": self.calls,
            "messages": self.messages,
        }

    def fly(self, episode: Episode) -> list[str]:
        self._hear(episode.brief)
        nudges = 0
        while True:
            reply = self._ask()
            call = next((block for block in reply["content"] if block["type"] == "tool_use"), None)
            if reply["stop_reason"] == "end_turn" and nudges < NUDGES:
                nudges += 1
                self.messages.append({"role": "user", "content": NUDGE})
            elif reply["stop_reason"] != "tool_use" or call is None:
                # Cut off, refused, or out of nudges. The grader sees a run without a report.
                raise MissionOver(episode.give_up())
            elif call["name"] == "finish":
                # Some models end a string with a stray newline. No site id has spaces in it.
                return [site.strip() for site in call["input"]["visited"]]
            else:
                try:
                    self._hear(episode.act(**call["input"]), call["id"])
                except Refused as refused:
                    self._hear({"type": "error", "message": str(refused)}, call["id"])

    def _ask(self) -> dict:
        answer = self.claude.create({**self.setup, "messages": self.messages})
        reply = answer.pop("message")
        self.calls.append(
            {
                "messages_sent": len(self.messages),
                "response_id": reply["id"],
                **answer,
                "model": reply["model"],
                "stop_reason": reply["stop_reason"],
                "stop_details": reply.get("stop_details"),
                "usage": reply["usage"],
            }
        )
        self.messages.append({"role": "assistant", "content": reply["content"]})
        wanted, got = self.setup["model"], reply["model"]
        if got != wanted and not got.startswith(f"{wanted}-"):  # A dated name is the same model.
            raise ApiError(f"Asked for {wanted} but {got} answered")
        return reply

    def _hear(self, line: dict, call: str | None = None) -> None:
        """Pass on a line from the rover: the brief, or the result of a tool call."""
        text = json.dumps(line, separators=(",", ":"))
        if call is None:
            content: str | list[dict] = text
        else:
            result = {"type": "tool_result", "tool_use_id": call, "content": text}
            content = [{**result, "is_error": True} if line["type"] == "error" else result]
        self.messages.append({"role": "user", "content": content})

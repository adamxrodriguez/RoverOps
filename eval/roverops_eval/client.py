"""Talks to roverops_episode, one JSON object per line each way."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Self

ROOT = Path(__file__).resolve().parents[2]


class MissionOver(Exception):
    """The run ended before the pilot finished: a crash, a dead battery, or no time left."""

    def __init__(self, result: dict):
        super().__init__(", ".join(result["failures"]) or "success")
        self.result = result


class Refused(Exception):
    """The program could not make sense of a line. It still cost a turn."""


def binary() -> Path:
    path = Path(os.environ.get("ROVEROPS_EPISODE", ROOT / "build" / "roverops_episode"))
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing. Run ./scripts/build.sh first.")
    return path


def velocity(mps: float) -> dict:
    return {"command": "set_velocity", "velocity_mps": mps}


def waypoint(x: float, y: float) -> dict:
    return {"command": "set_waypoint", "x_m": round(x, 2), "y_m": round(y, 2)}


def command(name: str) -> dict:
    return {"command": name}


class Episode:
    """One run of one mission. `brief` and `obs` are everything a pilot can know."""

    def __init__(self, mission: Path, structured_updates: bool = False):
        self.lines: list[dict] = []  # Everything said, both ways, for the trace.
        arguments = [str(binary()), "--mission", str(mission)]
        if structured_updates:
            arguments.append("--structured-updates")
        self._process = subprocess.Popen(
            arguments,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.brief = self._read()
        self.obs = self.brief["observation"]

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._process.kill()
        self._process.communicate()

    def act(self, commands: list[dict], wait_s: float, until_stopped: bool = False) -> dict:
        self._write(
            {
                "type": "act",
                "commands": commands,
                "wait_s": wait_s,
                "until_stopped": until_stopped,
            }
        )
        reply = self._read()
        if reply["type"] == "result":
            raise MissionOver(reply)
        if reply["type"] == "error":
            raise Refused(reply["message"])
        self.obs = reply
        return reply

    def finish(self, visited: list[str]) -> dict:
        self._write({"type": "finish", "visited": visited})
        reply = self._read()
        if reply["type"] != "result":
            raise Refused(reply.get("message", "finish was not accepted"))
        return reply

    def give_up(self) -> dict:
        """End the run without a report. That is a failed mission, and it is graded as one."""
        self._process.stdin.close()
        self._process.stdin = None  # Before Python 3.13, communicate() trips over a closed pipe.
        return self._read()

    def _write(self, line: dict) -> None:
        self.lines.append({"pilot": line})
        self._process.stdin.write(json.dumps(line) + "\n")
        self._process.stdin.flush()

    def _read(self) -> dict:
        text = self._process.stdout.readline()
        if not text:
            raise RuntimeError(f"roverops_episode stopped: {self._process.stderr.read().strip()}")
        line = json.loads(text)
        self.lines.append({"episode": line})
        return line

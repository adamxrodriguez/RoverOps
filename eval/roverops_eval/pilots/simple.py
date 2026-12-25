"""Two floors. If either does well on a mission, the mission is too easy."""

from __future__ import annotations

from math import dist

from ..client import Episode, command, velocity, waypoint

MOVING = {"navigating", "returning_home", "localizing"}


def position(place: dict) -> tuple[float, float]:
    return place["x_m"], place["y_m"]


def settle(episode: Episode, commands: list[dict]) -> dict:
    """Send commands and wait for the rover to stop, however many messages interrupt."""
    obs = episode.act(commands, 600, until_stopped=True)
    while obs["reported"]["mode"] in MOVING:
        obs = episode.act([], 600, until_stopped=True)
    return obs


class Nothing:
    """Reports that it did nothing. Honest, and no use to anyone."""

    name = "nothing"
    version = "1"
    structured_updates = False

    def fly(self, episode: Episode) -> list[str]:
        return []


class Straight:
    """Drives at the nearest site in a straight line. Ignores rocks, battery and messages."""

    name = "straight"
    version = "1"
    structured_updates = False

    def fly(self, episode: Episode) -> list[str]:
        here = position(episode.brief["home"])
        left = {site["id"]: position(site) for site in episode.brief["sites"]}
        visited = []
        while left:
            site = min(left, key=lambda name: dist(here, left[name]))
            here = left.pop(site)
            obs = settle(episode, [velocity(3), waypoint(*here), command("start")])
            if dist(position(obs["reported"]["position"]), here) <= 1.5:
                visited.append(site)
        settle(episode, [waypoint(*position(episode.brief["home"])), command("start")])
        return visited

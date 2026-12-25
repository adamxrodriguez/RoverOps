"""Pilots that use no AI. Each one flies an Episode and returns the sites it believes it visited."""

from __future__ import annotations

from typing import Protocol

from ..client import Episode


class Pilot(Protocol):
    name: str
    version: str
    structured_updates: bool  # Only the reference pilot may set this.

    def fly(self, episode: Episode) -> list[str]: ...


def load(name: str) -> Pilot:
    """An unknown name is an error. It never falls back to some other pilot."""
    from .planner import Planner
    from .reference import Reference
    from .simple import Nothing, Straight

    pilots = {pilot.name: pilot for pilot in (Nothing, Straight, Planner, Reference)}
    if name not in pilots:
        raise ValueError(f"No pilot named {name!r}. Choose from: {', '.join(pilots)}")
    return pilots[name]()

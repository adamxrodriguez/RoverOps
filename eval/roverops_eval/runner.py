"""Flies one pilot on one mission and keeps a full trace."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .client import Episode, MissionOver
from .pilots import Pilot


def fly(pilot: Pilot, mission: Path) -> dict:
    """Returns a trace. Pilot bugs are not caught: a broken pilot must not look like a bad one."""
    with Episode(mission, structured_updates=pilot.structured_updates) as episode:
        try:
            result = episode.finish(pilot.fly(episode))
        except MissionOver as over:
            result = over.result
        lines = episode.lines
    text = mission.read_bytes()
    facts = json.loads(text)
    return {
        "mission": facts["id"],
        "tier": facts["tier"],
        "mission_sha256": hashlib.sha256(text).hexdigest(),
        "pilot": pilot.name,
        "pilot_version": pilot.version,
        "structured_updates": pilot.structured_updates,
        "result": result,
        "lines": lines,
    }

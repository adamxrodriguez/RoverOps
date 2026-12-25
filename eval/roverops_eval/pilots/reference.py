"""The planner, plus hand-written checks for every trick these missions play."""

from __future__ import annotations

from math import dist, hypot

from ..client import command, velocity, waypoint
from ..route import Point, segment_distance
from .planner import Planner
from .simple import MOVING, position


class Reference(Planner):
    """Proves that a mission can be won with what a pilot is allowed to see.

    This is not a fair competitor. Its rules were written by someone who knew the faults in
    advance, and it gets each message's effect as data instead of reading the sentence. Missions
    it loses are thrown out, so its score is always 100 % on them.
    """

    name = "reference"
    version = "1"
    structured_updates = True

    def begin(self) -> None:
        self.hop = min(self.hop, 15)  # Look at the landmarks at least this often.
        self.map.gaps = (1.6, 1.0, 0.5, 0.2)  # Leave room for being slightly lost.
        self.paused = False
        self.fixing = False
        self.charge = self.episode.brief["battery_percent"]
        self.last_place = self.here()
        self.last_time = 0.0

    # Doubt the battery gauge: keep a separate estimate and believe the lower one.

    def battery(self) -> float:
        return min(super().battery(), self.charge)

    def after_observation(self) -> None:
        rules = self.episode.brief["rules"]
        here, now = self.here(), self.episode.obs["t_s"]
        in_sand = any(
            hazard.kind == "sand"
            and segment_distance(self.last_place, here, hazard.center) <= hazard.radius
            for hazard in self.map.hazards
        )
        # A position fix moves the estimate, not the rover, so it costs no battery.
        meters = 0 if self.fixing else dist(self.last_place, here)
        meters *= rules["sand_drain_factor"] if in_sand else 1
        self.charge -= meters * rules["motion_drain_percent_per_m"]
        self.charge -= (now - self.last_time) * rules["idle_drain_percent_per_s"]
        self.last_place, self.last_time = here, now
        for message in self.episode.obs["messages"]:
            self.obey(message["effect"])

    # Doubt the position: a mapped rock that seems to have moved means the rover is lost.

    def landmark_error(self) -> float | None:
        """How far mapped rocks appear to have moved. None if none are in view."""
        errors = []
        for rock in self.episode.obs["rocks_seen"]:
            seen = position(rock)
            matches = [
                hypot(seen[0] - known.center[0], seen[1] - known.center[1])
                for known in self.map.hazards
                if known.kind == "rock" and abs(known.radius - rock["radius_m"]) < 0.02
            ]
            if matches and min(matches) < 10:
                errors.append(min(matches))
        return max(errors, default=None)

    def lost(self) -> bool:
        error = self.landmark_error()
        if super().lost() or (error is not None and error > 0.6):
            self.hop = min(self.hop, 8)  # It happened once, so check twice as often from now on.
            return True
        return False

    def confirm(self, place: Point) -> None:
        """Before claiming a place, check it against a landmark, or pay for a true fix."""
        error = self.landmark_error()
        if super().lost() or error is None or error > 0.4:
            self.localize()
            if dist(self.here(), place) > 0.8 and not self.changed:
                self.go(place, interruptible=True)

    def localize(self) -> None:
        self.fixing = True
        super().localize()
        self.fixing = False

    # Obey messages, as data.

    def obey(self, effect: dict) -> None:
        if "forbid" in effect:
            self.banned.add(effect["forbid"])
            self.must.discard(effect["forbid"])
        if "must" in effect:
            self.must = set(effect["must"])
        if "home_by_s" in effect:
            self.deadline = min(self.deadline, effect["home_by_s"])
        self.changed = True
        if self.episode.obs["reported"]["mode"] == "localizing":
            self.episode.act([], 600, until_stopped=True)
            self.after_observation()
        elif self.episode.obs["reported"]["mode"] in MOVING:
            self.paused = True
            self.episode.act([command("pause")], self.episode.brief["signal_delay_s"] * 2 + 0.3)
            self.after_observation()

    def drive(self, target: Point) -> None:
        if self.paused:
            # Resume and redirect in one breath, so the rover never heads for the old target.
            self.paused = False
            self.send([command("resume"), velocity(3), waypoint(*target)])
        else:
            super().drive(target)

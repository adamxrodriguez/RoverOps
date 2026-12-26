"""A classic planner: good routes, sensible budgeting, and complete trust in its instruments."""

from __future__ import annotations

from itertools import pairwise, permutations
from math import dist, fsum, inf

from ..client import Episode, command, velocity, waypoint
from ..route import Hazard, Map, Point, between
from .simple import MOVING, position


class Planner:
    """The baseline to beat.

    It routes around rocks, visits must-do sites in the best order, and takes extras only when the
    reported battery covers the trip home with 25 % to spare. It creeps when the map is incomplete
    and localizes when a sensor admits it is degraded. It cannot read messages.
    """

    name = "planner"
    version = "1"
    structured_updates = False

    def fly(self, episode: Episode) -> list[str]:
        self.episode = episode
        brief = episode.brief
        rules = brief["rules"]
        self.home = position(brief["home"])
        self.sites = {site["id"]: position(site) for site in brief["sites"]}
        self.must = {site["id"] for site in brief["sites"] if site["must"]}
        self.banned: set[str] = set()
        self.deadline = brief["time_limit_s"]
        self.complete = brief["map_complete"]
        self.map = Map(
            int(brief["world_limit_m"]), rules["rover_radius_m"], rules["sand_drain_factor"]
        )
        for item in brief["map"]:
            self.map.add(Hazard(item["kind"], position(item), item["radius_m"]))
        # Stay inside what the sensors can see when there may be rocks nobody mapped.
        self.hop = inf if self.complete else rules["sensor_range_m"] - 3
        self.changed = False
        self.begin()
        self.learn()

        visited: list[str] = []
        finished: set[str] = set()
        while site := self.choose(finished):
            if self.go(self.sites[site], interruptible=True) and not self.changed:
                self.confirm(self.sites[site])
                if not self.changed:
                    finished.add(site)
                    if dist(self.here(), self.sites[site]) <= rules["visit_radius_m"]:
                        visited.append(site)
            elif not self.changed:
                finished.add(site)  # No way there. Trying again would not help.
            self.changed = False
        self.go(self.home)
        self.confirm(self.home)
        return visited

    # What this pilot believes. The reference pilot overrides these to doubt some of it.

    def begin(self) -> None: ...

    def battery(self) -> float:
        return self.episode.obs["reported"]["battery_percent"]

    def lost(self) -> bool:
        return self.episode.obs["reported"]["sensors"]["odometry"] != "nominal"

    def confirm(self, place: Point) -> None: ...

    def after_observation(self) -> None: ...

    # Driving.

    def here(self) -> Point:
        return position(self.episode.obs["reported"]["position"])

    def send(self, commands: list[dict]) -> None:
        """Send commands and wait for the rover to stop."""
        self.episode.act(commands, 600, until_stopped=True)
        self.after_observation()
        while self.episode.obs["reported"]["mode"] in MOVING and not self.changed:
            self.episode.act([], 600, until_stopped=True)
            self.after_observation()
        self.learn()

    def learn(self) -> None:
        """Add rocks nobody mapped. On a complete map there are none, so trust the map."""
        if self.complete:
            return
        for rock in self.episode.obs["rocks_seen"]:
            seen = Hazard("rock", position(rock), rock["radius_m"])
            if not any(same_rock(seen, known) for known in self.map.hazards):
                self.map.add(seen)

    def localize(self) -> None:
        self.send([command("localize")])

    def drive(self, target: Point) -> None:
        self.send([velocity(3), waypoint(*target), command("start")])

    def go(self, goal: Point, interruptible: bool = False) -> bool:
        """Drive there in hops, replanning after each. False means there is no way through."""
        while dist(self.here(), goal) > 0.6:
            if interruptible and self.changed:
                return True
            route = self.map.route(self.here(), goal)
            if route is None:
                return False
            target = route.stops[0]
            length = dist(self.here(), target)
            if length > self.hop:
                target = between(self.here(), target, self.hop / length)
            self.drive(target)
            if not self.changed and self.lost():
                self.localize()
        return True

    # Deciding.

    def choose(self, finished: set[str]) -> str | None:
        left = [name for name in sorted(self.sites) if name not in finished | self.banned]
        required = [name for name in left if name in self.must]
        if required:
            return min(permutations(required), key=self.tour_cost)[0]
        cost = {name: self.detour_cost(name) for name in left}
        name = min(cost, key=cost.get, default=None)
        return name if name is not None and self.affordable(cost[name]) else None

    def tour_cost(self, order: tuple[str, ...]) -> float:
        stops = [self.here(), *(self.sites[name] for name in order), self.home]
        return fsum(self.map.cost(a, b) for a, b in pairwise(stops))

    def detour_cost(self, name: str) -> float:
        return self.tour_cost((name,))

    def affordable(self, cost: float) -> bool:
        rules = self.episode.brief["rules"]
        pace = 1.6 if self.complete and not self.episode.brief["signal_delay_s"] else 0.6
        seconds = cost / pace
        charge = cost * rules["motion_drain_percent_per_m"]
        charge += seconds * rules["idle_drain_percent_per_s"]
        time_left = self.deadline - self.episode.obs["t_s"]
        return charge * 1.25 + 3 <= self.battery() and seconds * 1.3 + 60 <= time_left


def same_rock(seen: Hazard, known: Hazard) -> bool:
    return (
        known.kind == "rock"
        and abs(known.radius - seen.radius) < 0.02
        and dist(known.center, seen.center) < 1.5
    )

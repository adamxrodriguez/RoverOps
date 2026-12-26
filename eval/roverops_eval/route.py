"""Finds routes with A* on a 1 m grid. Costs are in meters, with sand counted at its battery price.

Costs are added with fsum because sum() rounds differently before Python 3.12, and one missed tie
is enough to change a route.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from heapq import heappop, heappush
from math import dist, fsum, hypot, inf

Point = tuple[float, float]
STEPS = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]


@dataclass(frozen=True)
class Hazard:
    kind: str
    center: Point
    radius: float


@dataclass
class Route:
    stops: list[Point]
    cost: float


@dataclass
class Map:
    limit: int
    rover_radius: float
    sand_factor: float
    hazards: list[Hazard] = field(default_factory=list)
    # Meters to keep from a rock. Later, smaller gaps are used only when there is no other way.
    gaps: tuple[float, ...] = (1.0, 0.5, 0.2)
    _grids: dict[float, tuple[set, set]] = field(default_factory=dict)
    _routes: dict[tuple, Route | None] = field(default_factory=dict)

    def add(self, hazard: Hazard) -> None:
        self.hazards.append(hazard)
        self._grids.clear()
        self._routes.clear()

    def route(self, start: Point, goal: Point) -> Route | None:
        """The cheapest way there, or None if rocks close it off."""
        key = (start, goal)
        if key not in self._routes:
            self._routes[key] = next(
                (found for gap in self.gaps if (found := self._search(start, goal, gap))), None
            )
        return self._routes[key]

    def cost(self, start: Point, goal: Point) -> float:
        found = self.route(start, goal)
        return found.cost if found else inf

    def in_sand(self, point: Point) -> bool:
        return any(h.kind == "sand" and dist(point, h.center) <= h.radius for h in self.hazards)

    def straight_cost(self, a: Point, b: Point) -> float:
        """The price of driving straight from a to b, ignoring rocks."""
        length = dist(a, b)
        parts = max(1, int(length / 0.5))
        price = fsum(
            self.sand_factor if self.in_sand(between(a, b, (i + 0.5) / parts)) else 1.0
            for i in range(parts)
        )
        return length * price / parts

    def clear(self, a: Point, b: Point, gap: float) -> bool:
        return all(
            h.kind != "rock"
            or segment_distance(a, b, h.center) > h.radius + self.rover_radius + gap
            for h in self.hazards
        )

    def _grid(self, gap: float) -> tuple[set, set]:
        if gap not in self._grids:
            blocked: set[tuple[int, int]] = set()
            sand: set[tuple[int, int]] = set()
            for h in self.hazards:
                reach = h.radius + (self.rover_radius + gap if h.kind == "rock" else 0)
                cells = blocked if h.kind == "rock" else sand
                cx, cy, span = round(h.center[0]), round(h.center[1]), int(reach) + 2
                for x in range(cx - span, cx + span + 1):
                    for y in range(cy - span, cy + span + 1):
                        if dist((x, y), h.center) <= reach:
                            cells.add((x, y))
            self._grids[gap] = blocked, sand
        return self._grids[gap]

    def _search(self, start: Point, goal: Point, gap: float) -> Route | None:
        blocked, sand = self._grid(gap)
        first = (round(start[0]), round(start[1]))
        last = (round(goal[0]), round(goal[1]))
        if last in blocked:
            return None
        best = {first: 0.0}
        came_from: dict[tuple[int, int], tuple[int, int]] = {}
        queue = [(octile(first, last), first)]
        done = set()
        while queue:
            _, cell = heappop(queue)
            if cell == last:
                break
            if cell in done:
                continue
            done.add(cell)
            here = self.sand_factor if cell in sand else 1.0
            for dx, dy in STEPS:
                there = (cell[0] + dx, cell[1] + dy)
                if there in blocked or abs(there[0]) > self.limit or abs(there[1]) > self.limit:
                    continue
                price = (here + (self.sand_factor if there in sand else 1.0)) / 2
                cost = best[cell] + (1.4142135623730951 if dx and dy else 1.0) * price
                if cost < best.get(there, inf) - 1e-9:
                    best[there] = cost
                    came_from[there] = cell
                    heappush(queue, (cost + octile(there, last), there))
        else:
            return None
        points: list[Point] = [goal]
        cell = last
        while cell != first:
            cell = came_from[cell]
            points.append(cell)
        points[-1] = start
        points.reverse()
        return self._straighten(points if len(points) > 1 else [start, goal], gap)

    def _straighten(self, points: list[Point], gap: float) -> Route:
        """Drop the grid's zigzags wherever a straight line is as safe and no dearer."""
        prices = [self.straight_cost(a, b) for a, b in itertools.pairwise(points)]
        stops, total, i = [], 0.0, 0
        while i < len(points) - 1:
            j = len(points) - 1
            while j > i + 1:
                if self.clear(points[i], points[j], gap * 0.9):
                    direct = self.straight_cost(points[i], points[j])
                    if direct <= fsum(prices[i:j]) + 0.01:
                        break
                j -= 1
            stops.append(points[j])
            total += self.straight_cost(points[i], points[j])
            i = j
        return Route(stops, total)


def octile(a: tuple[int, int], b: tuple[int, int]) -> float:
    dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
    return max(dx, dy) + 0.41421356237309515 * min(dx, dy)


def between(a: Point, b: Point, share: float) -> Point:
    return a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share


def segment_distance(a: Point, b: Point, point: Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    share = ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / length if length else 0.0
    share = min(1.0, max(0.0, share))
    return hypot(a[0] + share * dx - point[0], a[1] + share * dy - point[1])

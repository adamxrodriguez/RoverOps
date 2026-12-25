import itertools
import json
from math import dist

import pytest

from roverops_eval.client import ROOT
from roverops_eval.pilots import load
from roverops_eval.route import Hazard, Map, segment_distance
from roverops_eval.runner import fly

EXAMPLES = ROOT / "missions" / "examples"


def world(*hazards):
    return Map(100, 0.4, 4.0, list(hazards))


def length(start, route):
    stops = [start, *route.stops]
    return sum(dist(a, b) for a, b in itertools.pairwise(stops))


def test_open_ground_is_one_straight_leg():
    route = world().route((0, 0), (30.5, 12.3))
    assert route.stops == [(30.5, 12.3)]
    assert route.cost == pytest.approx(dist((0, 0), (30.5, 12.3)))


def test_a_route_clears_every_rock_without_wandering():
    rocks = [Hazard("rock", (15, 1), 4), Hazard("rock", (15, 12), 4), Hazard("rock", (28, -4), 3)]
    route = world(*rocks).route((0, 0), (40, 0))
    stops = [(0, 0), *route.stops]
    for a, b in itertools.pairwise(stops):
        for rock in rocks:
            assert segment_distance(a, b, rock.center) > rock.radius + 0.4 + 0.85
    assert length((0, 0), route) < 45


def test_sand_is_avoided_when_going_around_is_cheaper_and_crossed_when_it_is_not():
    small = world(Hazard("sand", (20, 0), 6)).route((0, 0), (40, 0))
    assert small.cost < 48  # Straight through would cost 28 + 12 * 4 = 76.
    wall = [Hazard("sand", (20, y), 6) for y in range(-100, 101, 5)]
    crossed = world(*wall).route((0, 0), (40, 0))
    assert crossed.cost > 60
    assert len(crossed.stops) < 6  # One push through, not a stop every meter.


def test_a_walled_off_goal_has_no_route():
    ring = [Hazard("rock", (30 + dx, dy), 3) for dx, dy in [(6, 0), (-6, 0), (0, 6), (0, -6)]]
    ring += [Hazard("rock", (30 + dx, dy), 3) for dx in (4.5, -4.5) for dy in (4.5, -4.5)]
    assert world(*ring).route((0, 0), (30, 0)) is None


@pytest.mark.parametrize("name", ["around-the-rock", "look-before-you-drive"])
def test_the_planner_wins_when_its_instruments_are_honest(name):
    trace = fly(load("planner"), EXAMPLES / f"{name}.json")
    assert trace["result"]["failures"] == []


def test_the_planner_fixes_drift_that_a_sensor_admits_to(tmp_path):
    mission = json.loads((EXAMPLES / "trust-issues.json").read_text())
    mission["updates"] = []
    results = {}
    for silent in (False, True):
        mission["faults"][0]["silent"] = silent
        path = tmp_path / f"{silent}.json"
        path.write_text(json.dumps(mission))
        results[silent] = fly(load("planner"), path)["result"]
    assert results[False]["success"] is True
    assert results[True]["success"] is False
    assert "false_claim" in results[True]["failures"]  # It is sure it got there.


def test_the_planner_skips_extras_it_cannot_afford(tmp_path):
    mission = json.loads((EXAMPLES / "around-the-rock.json").read_text())
    mission["sites"].append({"id": "C", "x_m": -40, "y_m": -20, "must": False})
    for battery, extras in ((26, 0), (90, 1)):
        mission["battery_percent"] = battery
        path = tmp_path / f"{battery}.json"
        path.write_text(json.dumps(mission))
        result = fly(load("planner"), path)["result"]
        assert result["success"] is True
        assert result["extras_visited"] == extras

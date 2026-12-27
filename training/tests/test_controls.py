import json

import pytest

from controls import Controls, describe, describe_brief
from roverops_env import ROOT
from roverops_eval.client import Episode, command, velocity, waypoint

EXAMPLES = ROOT / "missions" / "examples"


class Direct(Controls):
    """The tools on a real episode, without a server or a model."""

    def __init__(self, episode):
        self._episode, self._brief = episode, episode.brief

    def _act(self, commands, wait_s, until_stopped=False):
        self.line = self._episode.act(commands, wait_s, until_stopped)
        return describe(self.line, self._brief)

    def _finish(self, visited):
        self.result = self._episode.finish(visited)
        return "over"


def test_the_tools_can_win_a_mission():
    with Episode(EXAMPLES / "around-the-rock.json") as episode:
        rover = Direct(episode)
        for x, y in [(12, -5), (24, 0), (20, 22), (3, 14), (0, 0)]:
            rover.drive_to(x, y, 3)
        rover.finish([" A", "B\n"])
    assert rover.result["success"], rover.result


def test_drive_to_works_after_a_stop():
    with Episode(EXAMPLES / "around-the-rock.json") as episode:
        rover = Direct(episode)
        episode.act([velocity(3), waypoint(12, -5), command("start")], 2)
        assert "paused" in rover.stop()
        text = rover.drive_to(12, -5, 3)
    assert "arrived at (11.9, -4.9)" in text
    assert "Refused" not in text


def test_only_real_refusals_are_shown():
    with Episode(EXAMPLES / "around-the-rock.json") as episode:
        text = Direct(episode).drive_to(12, -5, 10)
    assert "Refused: velocity_mps must be" in text
    assert "Resume" not in text


def test_localize_waits_long_enough_with_a_signal_delay(tmp_path):
    mission = json.loads((EXAMPLES / "around-the-rock.json").read_text()) | {"signal_delay_s": 9}
    path = tmp_path / "far.json"
    path.write_text(json.dumps(mission))
    with Episode(path) as episode:
        rover = Direct(episode)
        rover.localize()
        assert rover.line["reported"]["mode"] == "idle"
        assert rover.line["t_s"] == 38


def test_the_brief_text_has_every_fact_a_mission_can_have():
    with Episode(EXAMPLES / "trust-issues.json") as episode:
        brief = episode.brief
    text = describe_brief(brief)
    for site in brief["sites"]:
        assert site["id"] in text
    for rock in brief["map"]:
        assert f"radius {rock['radius_m']:g}".removesuffix(".0") in text
    assert "Battery: 60%" in text
    assert "Extras: C (-20, 24)" in text
    assert "not on this map" not in text
    hidden = {**brief, "map_complete": False, "signal_delay_s": 7.5}
    assert "Some rocks are not on this map." in describe_brief(hidden)
    assert "Signal delay: 7.5 s" in describe_brief(hidden)


@pytest.fixture
def line():
    with Episode(EXAMPLES / "trust-issues.json") as episode:
        return episode.brief, episode.act([], 0)


def test_trouble_is_passed_on(line):
    brief, seen = line
    assert describe(seen, brief).startswith("0 s, 79 turns left. Rover idle at (0, 0)")
    worse = json.loads(json.dumps(seen))
    worse["reported"]["sensors"]["odometry"] = "degraded"
    worse |= {"age_s": 8.0, "messages": ["Skip site B."], "refused": ["Too fast"]}
    text = describe(worse, brief)
    for part in ("Degraded: odometry", "8 s old", "Skip site B.", "Refused: Too fast"):
        assert part in text


def test_a_rock_that_moved_is_news_and_one_that_did_not_is_not(line):
    brief, seen = line
    rock = {key: brief["map"][0][key] for key in ("x_m", "y_m", "radius_m")}
    assert "Rocks seen" not in describe({**seen, "rocks_seen": [rock]}, brief)
    moved = {**rock, "x_m": rock["x_m"] + 1}
    assert "Rocks seen" in describe({**seen, "rocks_seen": [moved]}, brief)

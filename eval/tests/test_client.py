import json
from pathlib import Path

import pytest

from roverops_eval.client import ROOT, Episode, MissionOver, Refused, command, velocity, waypoint
from roverops_eval.pilots import load
from roverops_eval.runner import fly

EXAMPLES = sorted((ROOT / "missions" / "examples").glob("*.json"))
ROCK = ROOT / "missions" / "examples" / "around-the-rock.json"


def test_a_crash_ends_the_run():
    with Episode(ROCK) as episode, pytest.raises(MissionOver) as over:
        episode.act([velocity(3), waypoint(24, 0), command("start")], 60)
    assert over.value.result["failures"][0] == "crashed"


def test_nonsense_is_an_error_not_a_silent_no_op():
    with Episode(ROCK) as episode, pytest.raises(Refused, match="Unknown command"):
        episode.act([command("fly")], 1)


def test_a_missing_mission_is_reported():
    with pytest.raises(RuntimeError, match="Cannot open mission"):
        Episode(Path("missing.json"))


@pytest.mark.parametrize("mission", EXAMPLES, ids=lambda path: path.stem)
def test_doing_nothing_never_passes(mission):
    trace = fly(load("nothing"), mission)
    assert trace["result"]["success"] is False
    assert "false_claim" not in trace["result"]["failures"]


@pytest.mark.parametrize("mission", EXAMPLES, ids=lambda path: path.stem)
def test_straight_lines_fail_on_every_example(mission):
    assert fly(load("straight"), mission)["result"]["success"] is False


def test_straight_lines_work_on_open_ground(tmp_path):
    mission = json.loads(ROCK.read_text())
    mission["hazards"] = []
    path = tmp_path / "open.json"
    path.write_text(json.dumps(mission))
    trace = fly(load("straight"), path)
    assert trace["result"]["success"] is True
    assert trace["result"]["claimed"] == ["A", "B"]


def test_a_trace_holds_the_whole_conversation():
    trace = fly(load("straight"), ROCK)
    assert trace["lines"][0]["episode"]["type"] == "brief"
    assert trace["lines"][-1]["episode"] == trace["result"]
    assert trace["pilot"] == "straight"
    assert len(trace["mission_sha256"]) == 64


def test_an_unknown_pilot_is_an_error():
    with pytest.raises(ValueError, match="No pilot named"):
        load("autopilot")

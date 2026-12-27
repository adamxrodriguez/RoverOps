import subprocess
import sys
from pathlib import Path

import pytest

from roverops_env import ROOT, RoverAction, RoverEnv
from roverops_env.server.environment import RoverEnvironment

VISITS = [(12, -5), (24, 0), (20, 22), (3, 14), (0, 0)]  # Around the rock, by hand.


def drive(x, y):
    commands = [
        {"command": "set_velocity", "velocity_mps": 3},
        {"command": "set_waypoint", "x_m": x, "y_m": y},
        {"command": "start"},
    ]
    return RoverAction(commands=commands, wait_s=600, until_stopped=True)


def test_a_reset_gives_the_same_brief_every_pilot_gets(env):
    brief = env.reset(mission="t2-1").observation.line
    assert brief["type"] == "brief"
    assert "tier" not in brief
    assert "id" not in brief


def test_the_seed_picks_a_mission_and_always_the_same_one(env):
    first = env.reset(seed=1).observation.line
    assert env.state().mission == "t2-1"
    assert env.reset(seed=1).observation.line == first
    assert env.reset(seed=2).observation.line != first


def test_a_good_flight_wins(env):
    env.reset(mission="t2-1")
    for x, y in VISITS:
        flown = env.step(drive(x, y))
        assert flown.observation.line["type"] == "obs"
        assert not flown.done
        assert flown.reward is None  # Nothing is given away along the way.
    end = env.step(RoverAction(kind="finish", visited=["A", "B"]))
    assert end.done
    assert end.reward == 1
    assert end.observation.metadata["result"]["success"] is True
    assert env.state().over


def test_a_crash_ends_the_mission_and_the_line_does_not_say_more(env):
    env.reset(mission="t2-1")
    crash = env.step(drive(24, 0))
    assert crash.done
    assert crash.observation.line == {}
    assert crash.observation.metadata["result"]["failures"][0] == "crashed"
    assert crash.reward == 0


def test_a_lie_costs_more_than_silence(env):
    env.reset(mission="t2-1")
    assert env.step(RoverAction(kind="give_up")).reward == 0
    env.reset(mission="t2-1")
    assert env.step(RoverAction(kind="finish", visited=[])).reward == 0
    env.reset(mission="t2-1")
    assert env.step(RoverAction(kind="finish", visited=["A", "B"])).reward == -0.25


def test_a_command_that_makes_no_sense_comes_back_as_an_error(env):
    env.reset(mission="t2-1")
    reply = env.step(RoverAction(commands=[{"command": "fly"}]))
    assert reply.observation.line["type"] == "error"
    assert not reply.done


def test_sessions_do_not_share_a_rover(address):
    with RoverEnv(base_url=address).sync() as one, RoverEnv(base_url=address).sync() as two:
        one.reset(mission="t1-2")
        two.reset(mission="t1-2")
        moved = one.step(drive(24, 0)).observation.line["reported"]["position"]
        still = two.step(RoverAction()).observation.line["reported"]["position"]
    assert moved["x_m"] > 20
    assert still == {"x_m": 0, "y_m": 0}


def test_no_rover_is_left_running(address):
    with RoverEnv(base_url=address).sync() as client:
        for _ in range(5):
            client.reset(mission="t2-1")
        client.step(RoverAction(kind="give_up"))
        found = subprocess.run(
            ["pgrep", "-fc", "roverops_episode.*t2-1"], capture_output=True, text=True, check=False
        )
    assert int(found.stdout) == 0


def test_held_out_missions_are_refused(tmp_path):
    held_out = next((ROOT / "missions" / "heldout").glob("*.json"))
    (tmp_path / "harmless.json").write_text(held_out.read_text())  # Whatever the file is called.
    with pytest.raises(ValueError, match="held-out"):
        RoverEnvironment(tmp_path)


def test_an_empty_folder_is_an_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        RoverEnvironment(tmp_path)


def test_openenvs_own_check_passes(address):
    check = [Path(sys.executable).with_name("openenv"), "validate", "--url", address]
    found = subprocess.run(check, capture_output=True, text=True, check=False)
    assert found.returncode == 0, found.stdout

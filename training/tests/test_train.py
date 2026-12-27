"""Needs TRL, like test_evaluate.py."""

import inspect
import json

import pytest

pytest.importorskip("trl")

import train
from settings import SMOKE_TEST, Settings, load, missions, save
from train import Rover, config


@pytest.fixture
def rover(address, monkeypatch, tmp_path):
    monkeypatch.setattr(train, "ADDRESS", address)
    monkeypatch.setattr(Rover, "log", tmp_path / "tries.jsonl")
    return Rover()


def test_the_model_is_offered_these_tools_and_no_others():
    public = {name for name, _ in inspect.getmembers(Rover, inspect.isfunction) if name[0] != "_"}
    assert public == {
        "reset",
        "get_reward",
        "drive_to",
        "wait",
        "stop",
        "localize",
        "finish",
    }  # TRL keeps the first two for itself.


def test_a_rover_flies_reports_and_is_paid_by_the_grader(rover, tmp_path):
    assert rover.reset(mission="t2-1", prompt="ignored").startswith("You must visit: A")
    for x, y in [(12, -5), (24, 0), (20, 22), (3, 14), (0, 0)]:
        assert "Rover arrived at" in rover.drive_to(x, y, 3)
    assert rover.finish(["A", "B"]) == "The mission is over."
    assert rover.get_reward() == 1
    (entry,) = map(json.loads, (tmp_path / "tries.jsonl").read_text().splitlines())
    assert entry["mission"] == "t2-1"
    assert entry["success"] is True
    assert len(entry["actions"]) == 6
    assert entry["actions"][-1] == {"kind": "finish", "visited": ["A", "B"]}


def test_the_model_never_hears_how_it_went(rover):
    rover.reset(mission="t2-1")
    assert rover.drive_to(24, 0) == "The mission is over."  # A crash.
    with pytest.raises(ValueError, match="The mission is over"):
        rover.drive_to(0, 0)
    assert rover.get_reward() == 0


def test_stopping_without_a_report_is_graded_once(rover, tmp_path):
    rover.reset(mission="t2-1")
    assert rover.get_reward() == rover.get_reward() == 0
    assert len((tmp_path / "tries.jsonl").read_text().splitlines()) == 1


def test_a_rover_can_be_used_again(rover):
    rover.reset(mission="t2-1")
    rover.finish(["A"])
    assert rover.get_reward() == -0.25
    rover.reset(mission="t1-2")
    assert "arrived" in rover.drive_to(24, 0)


def test_bad_commands_come_back_as_errors(rover):
    rover.reset(mission="t2-1")
    with pytest.raises(ValueError, match="wait_s"):
        rover.wait(9999)


def test_the_batch_is_what_the_settings_say(tmp_path):
    made = config(Settings(), tmp_path)
    total = made.per_device_train_batch_size * made.gradient_accumulation_steps
    assert total == Settings().missions_per_step * Settings().tries


def test_a_run_keeps_the_settings_it_started_with(tmp_path):
    save(Settings(), tmp_path)
    save(Settings(), tmp_path)
    assert load(tmp_path) == Settings()
    with pytest.raises(SystemExit, match="other settings"):
        save(SMOKE_TEST, tmp_path)


def test_training_missions_come_from_training_seeds(tmp_path):
    made = missions(tmp_path / "missions", {1: 2, 6: 1}, 1000)
    seeds = [int(path.stem.split("-")[1]) for path in made]
    assert len(made) == 3
    assert all(1000 <= seed < 1_000_000 for seed in seeds)
    assert missions(tmp_path / "missions", {1: 9}, 5000) == made  # Made once.

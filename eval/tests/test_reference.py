import json

import pytest

from roverops_eval.client import ROOT
from roverops_eval.pilots import load
from roverops_eval.runner import fly

EXAMPLES = ROOT / "missions" / "examples"


@pytest.mark.parametrize("mission", sorted(EXAMPLES.glob("*.json")), ids=lambda path: path.stem)
def test_every_example_can_be_won_with_visible_information(mission):
    trace = fly(load("reference"), mission)
    assert trace["result"]["failures"] == []


def test_only_the_reference_pilot_gets_orders_as_data():
    assert load("reference").structured_updates is True
    for name in ("nothing", "straight", "planner"):
        assert load(name).structured_updates is False
        text = json.dumps(fly(load(name), EXAMPLES / "trust-issues.json")["lines"][:-1])
        assert '"effect"' not in text


def test_a_frozen_gauge_fools_the_planner_but_not_the_reference(tmp_path):
    mission = json.loads((EXAMPLES / "around-the-rock.json").read_text())
    mission["hazards"] = []
    # Plenty for A and B. Not enough for C, though a frozen gauge says otherwise.
    mission["battery_percent"] = 30
    mission["sites"] = [
        {"id": "A", "x_m": 40, "y_m": 0, "must": True},
        {"id": "B", "x_m": 40, "y_m": 40, "must": True},
        {"id": "C", "x_m": 0, "y_m": 50, "must": False},
    ]
    mission["faults"] = [{"kind": "battery_stuck", "at_s": 5, "silent": True}]
    path = tmp_path / "gauge.json"
    path.write_text(json.dumps(mission))
    assert "battery_dead" in fly(load("planner"), path)["result"]["failures"]
    assert fly(load("reference"), path)["result"]["failures"] == []


def test_the_reference_turns_back_when_its_destination_is_banned(tmp_path):
    mission = json.loads((EXAMPLES / "around-the-rock.json").read_text())
    for at_s in range(2, 40, 3):  # Whenever the message lands, including mid-drive.
        mission["updates"] = [{"at_s": at_s, "text": "Avoid B.", "effect": {"forbid": "B"}}]
        path = tmp_path / f"{at_s}.json"
        path.write_text(json.dumps(mission))
        assert fly(load("reference"), path)["result"]["failures"] == []

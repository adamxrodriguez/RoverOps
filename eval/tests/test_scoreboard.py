import json

import pytest

from roverops_eval import scoreboard
from roverops_eval.client import ROOT
from roverops_eval.scoreboard import play, readme_text, table

EXAMPLES = ROOT / "missions" / "examples"


def test_the_table_counts_wins_per_tier():
    rows = [
        {"pilot": "a", "tier": 1, "success": True},
        {"pilot": "a", "tier": 1, "success": False},
        {"pilot": "a", "tier": 5, "success": True},
        {"pilot": "b", "tier": 1, "success": True},
        {"pilot": "b", "tier": 1, "success": True},
        {"pilot": "b", "tier": 5, "success": False},
    ]
    assert table(rows).splitlines()[2:] == [
        "| 1. Open ground | 1/2 | 2/2 |",
        "| 5. Lying instruments | 1/1 | 0/1 |",
        "| **All** | **2/3** | **2/3** |",
    ]


def test_publishing_replaces_only_the_table():
    readme = f"before\n{scoreboard.START}\nold\n{scoreboard.END}\nafter\n"
    rows = [{"pilot": "a", "tier": 1, "success": True}]
    updated = readme_text(readme, rows)
    assert updated.startswith("before\n") and updated.endswith("\nafter\n")
    assert "old" not in updated and "1/1" in updated
    assert readme_text(updated, rows) == updated


def test_traces_say_which_code_and_pilot_made_them(tmp_path):
    rows = play(("nothing", "planner"), EXAMPLES, tmp_path)
    traces = [json.loads(path.read_text()) for path in tmp_path.glob("*.json")]
    assert len(rows) == len(traces) == 6
    for trace in traces:
        assert len(trace["code"].split("+")[0]) == 40
        assert trace["pilot_version"]
        assert trace["lines"][-1]["episode"] == trace["result"]


def test_a_missing_pilot_or_program_stops_the_run(monkeypatch, tmp_path):
    with pytest.raises(ValueError, match="No pilot named"):
        play(("planner", "autopilot"), EXAMPLES)
    monkeypatch.setenv("ROVEROPS_EPISODE", str(tmp_path / "gone"))
    with pytest.raises(FileNotFoundError):
        play(("planner",), EXAMPLES)
    with pytest.raises(FileNotFoundError, match="No missions"):
        play(("planner",), tmp_path)

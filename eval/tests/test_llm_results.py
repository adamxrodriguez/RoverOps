import json

import pytest
from stand_in import MODEL, StandIn, tool

from roverops_eval import claude, cli, llm_results, llm_run, scoreboard
from roverops_eval.claude import API, Budget, Claude, Price
from roverops_eval.llm_results import NotPublishable, check, results, save
from roverops_eval.scoreboard import HELDOUT, frozen_missions, published_models, table

NAME = "claude-opus-5-6"


def made_up(**changes):
    """Traces with the right shape and invented contents. For testing the checks, nothing else."""
    call = {"model": NAME, "usage": {"input_tokens": 1, "output_tokens": 2}}
    setup = {"output_config": {"effort": "medium"}}
    llm = {"endpoint": API, "setup_sha256": "a", "setup": setup, "calls": [call], "cost_usd": 0.5}
    return [
        {
            "mission": mission,
            "mission_sha256": digest,
            "tier": int(mission[1]),
            "pilot": NAME,
            "pilot_version": "1",
            "code": "0" * 40,
            "started": "2000-01-01",
            "ended": "2000-01-02",
            "result": {"success": False, "failures": ["not_home"], "turns": 3},
            "llm": {**llm, **changes.get("llm", {})},
            **{key: value for key, value in changes.items() if key != "llm"},
        }
        for mission, digest in frozen_missions(HELDOUT)
    ]


def test_a_complete_real_run_passes():
    check(made_up(), NAME)
    check(made_up(llm={"calls": [{"model": f"{NAME}-20261201"}]}), NAME)


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"llm": {"endpoint": "http://127.0.0.1:1234"}}, "not https://api.anthropic.com"),
        ({"llm": {"calls": [{"model": MODEL}]}}, "stand-in, not a model answered"),
        ({"llm": {"calls": [{"model": "claude-sonnet-5-6"}]}}, "claude-sonnet-5-6 answered"),
        ({"llm": {"calls": []}}, "never asked"),
        ({"code": "0" * 40 + "+uncommitted"}, "uncommitted"),
        ({"mission_sha256": "0" * 64}, "do not match"),
    ],
)
def test_anything_else_is_refused(changes, reason):
    with pytest.raises(NotPublishable, match=reason):
        check(made_up(**changes), NAME)


def test_a_partial_or_mixed_run_is_refused():
    with pytest.raises(NotPublishable, match="59 flights"):
        check(made_up()[1:], NAME)
    mixed = made_up()[:30] + made_up(llm={"setup_sha256": "b"})[30:]
    with pytest.raises(NotPublishable, match="different settings"):
        check(mixed, NAME)


def test_the_stand_in_can_fly_every_held_out_mission_and_still_not_be_scored(monkeypatch, tmp_path):
    monkeypatch.setitem(claude.PRICES, MODEL, Price(1, 1, 1, 1))
    with StandIn([[tool("finish", visited=[])]]) as server:
        fake = Claude("not-a-key", Budget(1000), server.address)
        flown = llm_run.run(fake, MODEL, "medium", llm_run.heldout_missions(), tmp_path)
    assert len(flown) == 60
    with pytest.raises(NotPublishable, match=r"127\.0\.0\.1"):
        results(tmp_path, MODEL)


@pytest.fixture
def run_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(llm_run, "RUNS", tmp_path / "runs")
    folder = llm_run.heldout_folder(NAME)
    folder.mkdir(parents=True)
    for trace in made_up():
        (folder / f"{trace['mission']}.json").write_text(json.dumps(trace))
    broken = {"mission": "t3-1000002", "llm": {"cost_usd": 0.25}}
    (folder / "t3-1000002.unfinished-1.json").write_text(json.dumps(broken))
    monkeypatch.setattr(scoreboard, "RESULTS", tmp_path / "baselines.json")
    monkeypatch.setattr(llm_results, "RESULTS", tmp_path / "baselines.json")
    return folder


def test_results_tell_the_whole_story(run_folder):
    found = results(run_folder, NAME)
    assert found["cost_usd"] == 30.25  # What was spent on the interrupted flight counts too.
    assert found["interrupted"] == ["t3-1000002"]
    assert found["answered_as"] == [NAME]
    assert found["tokens"]["output_tokens"] == 120
    assert len(found["missions"][0]["trace_sha256"]) == 64


def test_published_models_join_the_table(run_folder):
    assert published_models() == []
    save(results(run_folder, NAME))
    rows = [{"pilot": "planner", "tier": 1, "success": True}, *published_models()]
    assert table(rows).splitlines()[0] == f"| Tier | Planner | {NAME} |"


def test_old_results_are_noticed_when_the_missions_change(run_folder):
    found = results(run_folder, NAME)
    found["missions"][0]["mission_sha256"] = "0" * 64
    save(found)
    with pytest.raises(ValueError, match="not about the current"):
        published_models()


def test_publishing_without_a_run_says_so(monkeypatch, tmp_path):
    monkeypatch.setattr(llm_run, "RUNS", tmp_path)
    with pytest.raises(SystemExit, match="Not published"):
        cli.main(["llm", "publish"])

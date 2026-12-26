import json

import pytest
from stand_in import MODEL, StandIn, tool

from roverops_eval import claude, cli, llm_run
from roverops_eval.claude import ApiError, Budget, BudgetReached, Claude, Price
from roverops_eval.client import ROOT
from roverops_eval.generate import HELDOUT_SEEDS, TIERS

EXAMPLES = sorted((ROOT / "missions" / "examples").glob("*.json"))
KEY = "sk-test-not-a-real-key"
QUIT = [tool("finish", visited=[])]


@pytest.fixture(autouse=True)
def separate(monkeypatch, tmp_path):
    monkeypatch.setitem(claude.PRICES, MODEL, Price(1, 1, 1, 1))
    monkeypatch.setattr(llm_run, "RUNS", tmp_path)
    return tmp_path


def run(server, folder, dollars=100.0, **options):
    pilot = Claude(KEY, llm_run.budget(dollars, folder), server.address, lambda _: None)
    said = []
    options = {"workers": 1, "say": said.append, **options}
    return llm_run.run(pilot, MODEL, "medium", EXAMPLES, folder, **options), said


def test_every_mission_leaves_a_complete_trace(tmp_path):
    with StandIn([QUIT]) as server:
        flown, said = run(server, tmp_path)
    assert len(flown) == len(said) == len(EXAMPLES) == len(list(tmp_path.iterdir()))
    for trace in flown:
        assert len(trace["code"].split("+")[0]) == 40
        assert len(trace["mission_sha256"]) == 64
        assert trace["pilot"] == trace["llm"]["calls"][0]["model"] == MODEL
        assert trace["lines"][-1]["episode"] == trace["result"]
        assert trace["llm"]["endpoint"] == server.address
        assert trace["started"] <= trace["ended"]


def test_the_key_is_in_no_file(tmp_path):
    with StandIn([QUIT]) as server:
        run(server, tmp_path)
    assert not any(KEY in path.read_text() for path in tmp_path.iterdir())


def test_a_run_that_breaks_off_goes_on_where_it_stopped(tmp_path):
    with StandIn([QUIT, {"status": 401}]) as server:
        with pytest.raises(ApiError):
            run(server, tmp_path)
        assert len(server.requests) == 2  # The third mission never started.
    (broken,) = tmp_path.glob("*.unfinished-1.json")
    assert "401" in json.loads(broken.read_text())["stopped_by"]
    with StandIn([QUIT]) as server:
        flown, said = run(server, tmp_path)
        assert len(server.requests) == 2  # The first mission was not flown again.
    assert len(flown) == 3
    assert said[0] == "1 of 3 are already done."
    assert broken.exists()  # The attempt that broke off stays on record.


def test_a_finished_run_cannot_be_flown_again(tmp_path):
    with StandIn([QUIT]) as server:
        before, _ = run(server, tmp_path)
        after, _ = run(server, tmp_path)
        assert len(server.requests) == 3
    assert before == after


def test_the_cap_counts_what_an_interrupted_run_already_spent(tmp_path):
    with StandIn([QUIT]) as server:
        run(server, tmp_path)
    already = llm_run.spent(tmp_path)
    assert already > 0
    assert llm_run.budget(5, tmp_path).spent == already


def test_at_the_cap_nothing_more_is_sent(tmp_path):
    with StandIn([QUIT]) as server:
        with pytest.raises(BudgetReached):
            run(server, tmp_path, dollars=0.001)
        assert server.requests == []


def test_a_closed_budget_sends_nothing():
    budget = Budget(100)
    budget.close()
    with pytest.raises(BudgetReached, match="Stopped"):
        budget.reserve(MODEL, {"max_tokens": 1})


def test_practice_missions_are_not_held_out_ones(tmp_path):
    missions = [json.loads(path.read_text()) for path in llm_run.practice_missions()]
    assert [mission["tier"] for mission in missions] == list(TIERS)
    seeds = [int(mission["id"].split("-")[1]) for mission in missions]
    assert all(llm_run.PRACTICE_SEED <= seed < HELDOUT_SEEDS for seed in seeds)


def practiced(setup, tiers=TIERS):
    folder = llm_run.practice_folder(MODEL, setup)
    folder.mkdir(parents=True)
    for tier in tiers:
        (folder / f"{tier}.json").write_text(json.dumps({"tier": tier, "result": {}}))


def test_held_out_missions_need_practice_with_the_same_settings(monkeypatch):
    monkeypatch.setattr(llm_run, "code_version", lambda: "0" * 40)
    practiced("a" * 64)
    llm_run.check_heldout(MODEL, "a" * 64)
    with pytest.raises(llm_run.NotAllowed, match="practice"):
        llm_run.check_heldout(MODEL, "b" * 64)
    practiced("b" * 64, tiers=[1, 2, 3])
    with pytest.raises(llm_run.NotAllowed, match="practice"):
        llm_run.check_heldout(MODEL, "b" * 64)


def test_a_new_prompt_does_not_buy_a_second_held_out_run(monkeypatch):
    monkeypatch.setattr(llm_run, "code_version", lambda: "0" * 40)
    practiced("a" * 64)
    practiced("b" * 64)
    folder = llm_run.heldout_folder(MODEL)
    folder.mkdir(parents=True)
    # Even an unfinished flight counts as having seen the missions.
    trace = {"mission": "t1-1000000", "llm": {"setup_sha256": "a" * 64}}
    (folder / "t1-1000000.unfinished-1.json").write_text(json.dumps(trace))
    llm_run.check_heldout(MODEL, "a" * 64)  # The same run may go on.
    with pytest.raises(llm_run.NotAllowed, match="other settings"):
        llm_run.check_heldout(MODEL, "b" * 64)


def test_held_out_runs_need_committed_code(monkeypatch):
    monkeypatch.setattr(llm_run, "code_version", lambda: "0" * 40 + "+uncommitted")
    practiced("a" * 64)
    with pytest.raises(llm_run.NotAllowed, match="Commit"):
        llm_run.check_heldout(MODEL, "a" * 64)


def test_a_changed_held_out_mission_is_noticed(monkeypatch, tmp_path):
    assert len(llm_run.heldout_missions()) == 60
    (tmp_path / "easy.json").write_text("{}")
    (tmp_path / "SHA256SUMS").write_text(f"{'0' * 64}  easy.json\n")
    monkeypatch.setattr(llm_run, "HELDOUT", tmp_path)
    with pytest.raises(llm_run.NotAllowed, match="not the mission"):
        llm_run.heldout_missions()


def test_the_estimate_scales_each_tier_by_ten():
    practice = [{"tier": tier, "llm": {"cost_usd": tier / 10}} for tier in TIERS]
    assert llm_run.heldout_estimate(practice) == pytest.approx(21)


def test_the_command_line_offers_real_models_only(monkeypatch):
    monkeypatch.delitem(claude.PRICES, MODEL)
    with pytest.raises(SystemExit):
        cli.main(["llm", "practice", "--model", MODEL])


def test_a_held_out_run_needs_a_cap():
    with pytest.raises(SystemExit, match="--cap"):
        cli.main(["llm", "heldout"])


def test_the_whole_practice_command(monkeypatch, capsys, tmp_path):
    """Everything between the command and the network, with the stand-in at the other end."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    with StandIn([QUIT]) as server:
        real = Claude

        def connect(key, budget):
            assert key == KEY
            return real(key, budget, server.address)

        monkeypatch.setattr(cli, "Claude", connect)
        assert cli.main(["llm", "practice", "--model", MODEL]) == 0
        assert len(server.requests) == 6
    printed = capsys.readouterr().out
    assert "| **All** | **0/6** |" in printed
    assert "python3 eval llm heldout" in printed
    assert KEY not in printed

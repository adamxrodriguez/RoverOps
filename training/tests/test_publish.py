"""Needs TRL, like test_evaluate.py. The runs here are made up, to test the checks."""

import json
from dataclasses import asdict

import pytest

pytest.importorskip("trl")

from publish import NotPublishable, results
from roverops_eval.scoreboard import HELDOUT, frozen_missions
from settings import SMOKE_TEST, Settings


@pytest.fixture
def make(tmp_path):
    def make(smoke=False, missing=0, trained_with="0" * 40, **changes):
        (tmp_path / "adapter").mkdir()
        (tmp_path / "adapter" / "weights").write_text("made up")
        from evaluate import hash_folder

        adapter = hash_folder(tmp_path / "adapter")
        settings = SMOKE_TEST if smoke else Settings()
        (tmp_path / "settings.json").write_text(json.dumps(asdict(settings)))
        (tmp_path / "training.json").write_text(
            json.dumps({"smoke_test": smoke, "code": trained_with})
        )
        for when in ("before", "after"):
            folder = tmp_path / f"heldout-{when}"
            folder.mkdir()
            about = {"when": when, "adapter_sha256": adapter, "versions": {}}
            for name, digest in frozen_missions(HELDOUT)[missing if when == "after" else 0 :]:
                trace = {
                    "mission": name,
                    "mission_sha256": digest,
                    "tier": int(name[1]),
                    "pilot": f"qwen3-1.7b-{when}",
                    "pilot_version": "1",
                    "code": changes.get("code", "0" * 40),
                    "result": {"success": when == "before", "failures": [], "turns": 1},
                    "small_model": about | changes.get("about", {}),
                }
                (folder / f"{name}.json").write_text(json.dumps(trace))
        return tmp_path

    return make


def test_a_loss_is_published_like_a_win(make):
    before, after = results(make())  # In this made-up run, training made things worse.
    assert sum(row["success"] for row in before["missions"]) == 60
    assert sum(row["success"] for row in after["missions"]) == 0
    assert [before["model"], after["model"]] == ["qwen3-1.7b-before", "qwen3-1.7b-after"]


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"smoke": True}, "smoke test"),
        ({"missing": 1}, "59 flights after"),
        ({"code": "0+uncommitted"}, "flown with uncommitted"),
        ({"trained_with": "0+uncommitted"}, "trained with uncommitted"),
        ({"about": {"adapter_sha256": "other"}}, "another run"),
        ({"about": {"when": "before"}}, "another run"),
    ],
)
def test_anything_else_is_refused(make, changes, reason):
    with pytest.raises(NotPublishable, match=reason):
        results(make(**changes))

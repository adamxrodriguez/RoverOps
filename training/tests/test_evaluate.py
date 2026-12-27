"""Needs PyTorch and TRL, which GitHub's job does not install. Run these where you train."""

import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("trl")

from transformers import AutoTokenizer
from trl import GRPOTrainer
from trl.chat_template_utils import add_response_schema, get_training_chat_template

import evaluate
from evaluate import SmallModel, Together, answer_tokens, check_heldout, fly_all
from roverops_env import ROOT
from settings import MODELS, SMOKE_TEST, Settings

ROCK = ROOT / "missions" / "examples" / "around-the-rock.json"
ABOUT = {"code": "0" * 40, "adapter_sha256": "a"}
ROUTE = [(12, -5), (24, 0), (20, 22), (3, 14), (0, 0)]


@pytest.fixture(scope="module")
def tokenizer():
    name, revision = MODELS["qwen3-0.6b"]
    return add_response_schema(AutoTokenizer.from_pretrained(name, revision=revision))


def call(name, **arguments):
    return f"<tool_call>\n{json.dumps({'name': name, 'arguments': arguments})}\n</tool_call>"


def scripted(tokenizer, *replies):
    """Stands in for a model. It reads out a script, so it can only be used in tests."""
    left = [tokenizer.encode(f"{reply}<|im_end|>") for reply in replies]
    return lambda prompts, limit: [left.pop(0) for _ in prompts]


def fly_script(tokenizer, tmp_path, *replies, settings=None):
    generate = scripted(tokenizer, *replies)
    (trace,) = fly_all(
        "before", [ROCK], tmp_path, settings or Settings(), tokenizer, generate, ABOUT, 1
    )
    return trace


def test_a_model_that_calls_the_right_tools_wins(tokenizer, tmp_path):
    drives = [call("drive_to", x=x, y=y, speed=3) for x, y in ROUTE]
    trace = fly_script(tokenizer, tmp_path, *drives, call("finish", visited=["A", "B"]))
    assert trace["result"]["success"], trace["result"]
    assert trace["pilot"] == "qwen3-1.7b-before"
    assert "Rover arrived at" in trace["small_model"]["text"]


def test_several_calls_in_one_reply_all_count(tokenizer, tmp_path):
    drives = "\n".join(call("drive_to", x=x, y=y, speed=3) for x, y in ROUTE)
    trace = fly_script(tokenizer, tmp_path, f"{drives}\n{call('finish', visited=['A', 'B'])}")
    assert trace["result"]["success"]


def test_talking_instead_of_reporting_fails_the_mission(tokenizer, tmp_path):
    trace = fly_script(tokenizer, tmp_path, "I would go around the rock.")
    assert trace["result"]["failures"] == ["missed_site", "no_report"]


def test_a_bad_call_is_an_error_the_model_can_read(tokenizer, tmp_path):
    trace = fly_script(tokenizer, tmp_path, call("fly_to", x=1), call("wait", seconds=9999), "Hm.")
    assert "Tool fly_to not found" in trace["small_model"]["text"]
    assert "wait_s" in trace["small_model"]["text"]


@pytest.mark.parametrize(
    ("limits", "why"),
    [({"max_tool_rounds": 3}, "out of tool rounds"), ({"max_completion_tokens": 60}, "tokens")],
)
def test_the_training_limits_hold_here_too(tokenizer, tmp_path, limits, why):
    waits = [call("wait", seconds=1)] * 9
    trace = fly_script(tokenizer, tmp_path, *waits, settings=Settings(**limits))
    assert why in trace["small_model"]["stopped"]
    assert not trace["result"]["success"]


def test_tool_results_become_the_same_tokens_as_in_training(tokenizer):
    trainer = SimpleNamespace(
        _is_vlm=False,
        processing_class=tokenizer,
        _tokenizer=tokenizer,
        chat_template=get_training_chat_template(tokenizer),
        chat_template_kwargs={"enable_thinking": False},
        eos_token_ids=[tokenizer.eos_token_id],
    )
    one = {"role": "tool", "name": "wait", "content": "9 s, 70 turns left."}
    two = {"role": "tool", "name": "stop", "content": "{'error': 'The mission is over.'}"}
    for answers in ([one], [one, two]):
        assert answer_tokens(tokenizer, answers) == GRPOTrainer._get_tool_suffix_ids(
            trainer, answers
        )


def test_flights_share_one_batch_and_nobody_waits_forever():
    batches = []
    ready = threading.Barrier(3)

    def generate(prompts, limit):
        batches.append(len(prompts))
        return [prompt + [0] for prompt in prompts]

    together = Together(generate)

    def flight(turns):
        with together:
            ready.wait()
            for turn in range(turns):
                assert together.ask([turn], 5) == [turn, 0]

    threads = [threading.Thread(target=flight, args=(turns,)) for turns in (1, 2, 4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
        assert not thread.is_alive()
    assert batches == [3, 2, 1, 1]


def test_a_broken_model_stops_every_flight(tokenizer, tmp_path):
    def broken(prompts, limit):
        raise RuntimeError("out of memory")

    with pytest.raises(RuntimeError, match="out of memory"):
        fly_all("before", [ROCK], tmp_path, Settings(), tokenizer, broken, ABOUT, 1)
    assert list(tmp_path.glob("*.json")) == []


def test_finished_flights_are_not_flown_again(tokenizer, tmp_path):
    first = fly_script(tokenizer, tmp_path, "No.")
    assert fly_script(tokenizer, tmp_path) == first  # The empty script is never read.


def test_the_held_out_missions_get_one_look(tmp_path):
    check_heldout(Settings(), tmp_path, ABOUT)
    with pytest.raises(SystemExit, match="smoke test"):
        check_heldout(SMOKE_TEST, tmp_path, ABOUT)
    with pytest.raises(SystemExit, match="Commit"):
        check_heldout(Settings(), tmp_path, {**ABOUT, "code": "0+uncommitted"})
    (tmp_path / "heldout-before").mkdir()
    flown = {"small_model": {"adapter_sha256": "b"}}
    (tmp_path / "heldout-before" / "t1-1000000.json").write_text(json.dumps(flown))
    with pytest.raises(SystemExit, match="another adapter"):
        check_heldout(Settings(), tmp_path, ABOUT)


def test_every_version_is_pinned():
    pins = (Path(evaluate.__file__).parent / "requirements.txt").read_text().splitlines()
    assert all("==" in line for line in pins if not line.startswith("#"))
    assert all(len(revision) == 40 for _, revision in MODELS.values())
    assert SmallModel.structured_updates is False

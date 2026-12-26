import itertools
import json

import pytest
from stand_in import MODEL, StandIn, say, thought, tool

from roverops_eval import claude
from roverops_eval.claude import ApiError, Budget, Claude, Price
from roverops_eval.client import ROOT, Episode, command, velocity, waypoint
from roverops_eval.pilots import load
from roverops_eval.pilots.llm import NUDGE, NUDGES, PROMPT, TOOLS, Llm
from roverops_eval.runner import fly

ROCK = ROOT / "missions" / "examples" / "around-the-rock.json"


@pytest.fixture(autouse=True)
def price(monkeypatch):
    monkeypatch.setitem(claude.PRICES, MODEL, Price(1, 1, 1, 1))


def drive(x, y):
    commands = [
        {"command": "set_velocity", "velocity_mps": 3},
        {"command": "set_waypoint", "x_m": x, "y_m": y},
        {"command": "start"},
    ]
    return tool("act", commands=commands, wait_s=600, until_stopped=True)


# A route a person worked out for this one mission.
AROUND = [
    [thought("The straight line hits the rock."), drive(12, -5)],
    [drive(24, 0)],
    [drive(20, 22)],
    [drive(3, 14)],
    [drive(0, 0)],
    [tool("finish", visited=["A", "B"])],
]


def run(script, mission=ROCK):
    with StandIn(script) as server:
        pilot = Llm(Claude("not-a-key", Budget(100), server.address, lambda _: None), MODEL)
        return fly(pilot, mission)["result"], pilot, server.requests


def test_tool_calls_reach_the_rover_and_the_report_is_graded():
    result, _, requests = run(AROUND)
    assert result["success"], result
    assert result["turns"] == 5
    assert len(requests) == 6


def test_the_model_sees_the_brief_and_nothing_else():
    _, _, requests = run(AROUND)
    first = requests[0]["messages"]
    assert len(first) == 1
    brief = json.loads(first[0]["content"])
    assert brief["type"] == "brief"
    assert "tier" not in first[0]["content"]
    assert "around-the-rock" not in json.dumps(requests)


def test_the_conversation_only_grows_and_replies_go_back_unchanged():
    _, pilot, requests = run(AROUND)
    for earlier, later in itertools.pairwise(requests):
        assert later["messages"][: len(earlier["messages"])] == earlier["messages"]
        assert {**later, "messages": []} == {**earlier, "messages": []}
    thinking = requests[1]["messages"][1]["content"][0]
    assert thinking == AROUND[0][0]  # Signature included.
    assert pilot.messages[: len(requests[-1]["messages"])] == requests[-1]["messages"]


def test_the_record_can_rebuild_every_request():
    _, pilot, requests = run([AROUND[0], {"status": 529}, *AROUND[1:]])
    record = json.loads(json.dumps(pilot.record()))
    rebuilt = [
        {**record["setup"], "messages": record["messages"][: call["messages_sent"]]}
        for call in record["calls"]
    ]
    assert rebuilt == [requests[0], *requests[2:]]  # One of them was sent twice.
    assert record["messages"][-1]["content"][0]["name"] == "finish"


def test_the_record_names_the_model_and_every_request():
    _, pilot, _ = run([AROUND[0], {"status": 529}, *AROUND[1:]])
    record = pilot.record()
    first, second = record["calls"][:2]
    assert first["response_id"] == "standin_0"
    assert first["request_id"] == "standin_request_1"
    assert first["model"] == MODEL
    assert first["usage"]["output_tokens"] == 200
    assert first["retries"] == []
    assert "529" in second["retries"][0]
    assert record["cost_usd"] == pytest.approx(sum(call["cost_usd"] for call in record["calls"]))
    assert "not-a-key" not in json.dumps(record)


def test_any_change_to_the_setup_shows():
    def digest(**options):
        return Llm(Claude("not-a-key", Budget(1)), MODEL, **options).setup_sha256()

    assert digest() == digest()
    assert digest(effort="high") != digest()


def test_a_tool_result_answers_the_call_that_asked():
    _, _, requests = run(AROUND)
    call = requests[1]["messages"][1]["content"][1]
    (answer,) = requests[1]["messages"][2]["content"]
    assert answer["tool_use_id"] == call["id"]
    assert json.loads(answer["content"])["type"] == "obs"


def test_a_line_the_rover_cannot_read_is_an_error_the_model_can_see():
    bad = tool("act", commands=[], wait_s=9999, until_stopped=False)
    result, _, requests = run([[bad], [tool("finish", visited=[])]])
    (answer,) = requests[1]["messages"][2]["content"]
    assert answer["is_error"] is True
    assert "wait_s" in answer["content"]
    assert result["turns"] == 1  # It still cost one.


def test_a_crash_ends_the_mission_without_another_request():
    result, _, requests = run([[drive(24, 0)]])
    assert result["failures"][0] == "crashed"
    assert len(requests) == 1


def test_eighty_turns_is_the_limit():
    wait = tool("act", commands=[], wait_s=0, until_stopped=False)
    result, _, requests = run([[wait]])
    assert result["failures"][0] == "turn_limit"
    assert len(requests) == 81  # The one that went over the limit is what ended it.


def test_a_model_that_will_not_use_its_tools_gets_a_few_reminders_and_then_fails():
    result, pilot, requests = run([[say("I would rather talk about it.")]])
    assert result["failures"] == ["missed_site", "no_report"]
    assert len(requests) == 1 + NUDGES
    assert [m["content"] for m in pilot.messages if m["content"] == NUDGE] == [NUDGE] * NUDGES


@pytest.mark.parametrize(
    "reason",
    ["max_tokens", "refusal", "model_context_window_exceeded", "schema_enforcement_failed"],
)
def test_a_reply_that_cannot_be_used_fails_the_mission_and_is_not_retried(reason):
    result, _, requests = run([{"blocks": [drive(12, -5)], "stop_reason": reason}])
    assert result["failures"] == ["missed_site", "no_report"]
    assert result["turns"] == 0  # A half-finished command is never sent.
    assert len(requests) == 1


def test_an_answer_from_another_model_stops_the_run():
    with pytest.raises(ApiError, match="some-other-model answered"):
        run([{"blocks": [drive(12, -5)], "model": "some-other-model"}])


def test_an_unreachable_model_stops_the_run_instead_of_scoring_zero():
    with pytest.raises(ApiError):
        run([[drive(12, -5)], {"status": 401}])


def test_a_model_is_not_a_pilot_you_can_load_by_name():
    with pytest.raises(ValueError, match="No pilot named"):
        load(MODEL)


def test_the_instructions_cover_every_rule_and_command():
    with Episode(ROCK) as episode:
        missing = [rule for rule in episode.brief["rules"] if rule not in PROMPT]
    assert missing == []
    commands = TOOLS[0]["input_schema"]["properties"]["commands"]["items"]["anyOf"]
    for each in commands:
        for name in each["properties"]["command"]["enum"]:
            assert name in PROMPT


@pytest.mark.parametrize(
    ("first_leg", "low", "high"),
    [((15, 0, 60, True), 0.1, 0.5), ((60, 0, 10, False), 3.0, 4.0)],
    ids=["from a stop", "at full speed"],
)
def test_the_instructions_are_right_about_turning(tmp_path, first_leg, low, high):
    """Drive out along x, turn right around, and see how far the rover strays from the line."""
    path = tmp_path / "open.json"
    path.write_text(json.dumps(json.loads(ROCK.read_text()) | {"hazards": []}))
    x, y, wait_s, until_stopped = first_leg
    with Episode(path) as episode:
        episode.act([velocity(3), waypoint(x, y), command("start")], wait_s, until_stopped)
        episode.act([waypoint(-20, 0), command("start")], 0)
        track = [episode.act([], 0.25)["reported"]["position"]["y_m"] for _ in range(40)]
    assert low < max(map(abs, track)) < high


def test_tools_stay_inside_what_strict_mode_accepts():
    def check(schema):
        assert not {"minimum", "maximum", "minItems", "maxItems", "oneOf"} & schema.keys()
        assert not {"anyOf", "type"} <= schema.keys()
        if schema.get("type") == "object":
            assert schema["additionalProperties"] is False
            assert set(schema["required"]) == set(schema["properties"])
        for inner in [
            *schema.get("properties", {}).values(),
            *schema.get("anyOf", []),
            *([schema["items"]] if "items" in schema else []),
        ]:
            check(inner)

    for each in TOOLS:
        assert each["strict"] is True
        check(each["input_schema"])

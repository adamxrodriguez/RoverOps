import pytest
from stand_in import USAGE, StandIn, say

from roverops_eval.claude import API, PRICES, ApiError, Budget, BudgetReached, Claude, cost

KEY = "sk-test-not-a-real-key"
BODY = {
    "model": "claude-sonnet-5-6",
    "max_tokens": 1000,
    "messages": [{"role": "user", "content": "hi"}],
}


def connect(server, dollars=5.0):
    waits = []
    return Claude(KEY, Budget(dollars), server.address, waits.append), waits


def test_a_reply_comes_back_with_its_ids_and_cost():
    with StandIn([[say("hello")]]) as server:
        claude, waits = connect(server)
        reply = claude.create(BODY)
    assert reply["message"]["id"] == "standin_0"
    assert reply["request_id"] == "standin_request_1"
    assert reply["cost_usd"] == pytest.approx(cost(BODY["model"], USAGE))
    assert claude.budget.spent == pytest.approx(reply["cost_usd"])
    assert server.headers[0]["anthropic-version"] == "2026-10-21"
    assert waits == []


def test_cost_adds_up_every_kind_of_token():
    million = dict.fromkeys(USAGE, 1_000_000)
    assert cost("claude-opus-5-6", million) == pytest.approx(4 + 5 + 0.20 + 20)


def test_trouble_reaching_the_api_is_retried_and_recorded():
    script = [
        {"status": 529, "error": "overloaded_error"},
        {"hang_up": True},
        {"status": 429, "error": "rate_limit_error", "headers": {"retry-after": "7"}},
        [say("hello")],
    ]
    with StandIn(script) as server:
        claude, waits = connect(server)
        reply = claude.create(BODY)
    assert len(reply["retries"]) == 3
    assert "overloaded_error" in reply["retries"][0]
    assert reply["retries"][1].startswith("network")
    assert waits[2] == 7
    assert server.requests[0] == server.requests[3]  # The same question every time.
    # The dropped connection may have been billed, so it counts toward the cap as well.
    assert claude.budget.spent > reply["cost_usd"] + 0.01


@pytest.mark.parametrize(
    "line",
    [
        {"status": 400, "error": "invalid_request_error"},
        {"status": 401, "error": "authentication_error"},
        {"status": 429, "error": "rate_limit_error"},  # No retry-after: a spend limit.
        {"status": 500, "headers": {"x-should-retry": "false"}},
    ],
    ids=lambda line: str(line["status"]),
)
def test_errors_that_waiting_cannot_fix_stop_at_once(line):
    with StandIn([line]) as server:
        claude, waits = connect(server)
        with pytest.raises(ApiError, match=str(line["status"])):
            claude.create(BODY)
        assert len(server.requests) == 1
    assert waits == []


def test_it_gives_up_with_an_error_and_never_an_invented_reply():
    with StandIn([{"status": 503}]) as server:
        claude, _ = connect(server)
        with pytest.raises(ApiError, match="after 6 tries"):
            claude.create(BODY)
        assert len(server.requests) == 6


def test_the_cap_is_checked_before_a_request_is_sent():
    with StandIn([[say("hello")]]) as server:
        claude, _ = connect(server, dollars=0.0101)  # The output alone could cost $0.01.
        with pytest.raises(BudgetReached):
            claude.create({**BODY, "messages": [{"role": "user", "content": "x" * 100}]})
        assert server.requests == []


def test_requests_in_flight_count_toward_the_cap():
    budget = Budget(0.025)
    budget.reserve("claude-sonnet-5-6", BODY)
    budget.reserve("claude-sonnet-5-6", BODY)
    with pytest.raises(BudgetReached):
        budget.reserve("claude-sonnet-5-6", BODY)


def test_a_lost_request_is_counted_as_if_it_was_billed():
    with StandIn([{"status": 503}]) as server:
        claude, _ = connect(server)
        with pytest.raises(ApiError):
            claude.create(BODY)
    assert claude.budget.spent > 0.01


def test_a_model_without_a_price_is_refused():
    with StandIn([[say("hello")]]) as server:
        claude, _ = connect(server)
        with pytest.raises(ApiError, match="No price"):
            claude.create({**BODY, "model": "mystery-model"})
        assert server.requests == []


def test_the_key_never_shows_up_in_errors_or_printouts():
    with StandIn([{"status": 401, "error": "authentication_error"}]) as server:
        claude, _ = connect(server)
        with pytest.raises(ApiError) as error:
            claude.create(BODY)
        assert server.headers[0]["x-api-key"] == KEY  # Sent where it belongs.
    assert KEY not in str(error.value) + repr(claude)


def test_prices_cover_the_current_models_and_the_address_is_the_real_one():
    assert set(PRICES) == {"claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5"}
    assert API == "https://api.anthropic.com"

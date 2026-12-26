"""A small client for the Claude Messages API, with a hard spending cap.

Retries cover trouble reaching the API and nothing else. An answer that arrives is never asked for
again because it was a bad answer: that would be picking the best of several tries.
"""

from __future__ import annotations

import http.client
import json
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

API = "https://api.anthropic.com"
VERSION = "2026-10-21"
TRIES = 6
TIMEOUT_S = 600


@dataclass(frozen=True)
class Price:
    """US dollars per million tokens."""

    input: float
    cache_write: float  # Kept for 5 minutes.
    cache_read: float
    output: float


# From https://platform.claude.com/docs/en/about-claude/pricing on 2026-12-26. A model that is not
# listed cannot be used, because without a price there is no cap. Haiku 5.5 costs more once a
# prompt passes 100,000 tokens, so it is priced at that higher rate throughout.
PRICES = {
    "claude-opus-5-6": Price(4.00, 5.00, 0.20, 20.00),
    "claude-sonnet-5-6": Price(2.00, 2.50, 0.10, 10.00),
    "claude-haiku-5-5": Price(0.50, 0.625, 0.05, 2.50),
}


class ApiError(Exception):
    """The API could not be used. Nothing was made up in its place."""


class BudgetReached(Exception):
    """The next request could have gone over the cap, so it was not sent."""


def cost(model: str, usage: dict) -> float:
    price = PRICES[model]
    return (
        usage["input_tokens"] * price.input
        + (usage.get("cache_creation_input_tokens") or 0) * price.cache_write
        + (usage.get("cache_read_input_tokens") or 0) * price.cache_read
        + usage["output_tokens"] * price.output
    ) / 1_000_000


class Budget:
    """Dollars shared by every mission in a run.

    Each request first reserves the most it could cost. That way the cap holds even with several
    missions in the air, and it is checked before money is spent, not after.
    """

    def __init__(self, limit: float, spent: float = 0.0):
        self.limit = limit
        self.spent = spent
        self._closed = False
        self._reserved = 0.0
        self._lock = threading.Lock()

    def reserve(self, model: str, body: dict) -> float:
        price = PRICES[model]
        # A token is usually several bytes, so counting one for each is always too high.
        prompt = len(json.dumps(body).encode()) * price.cache_write
        amount = (prompt + body["max_tokens"] * price.output) / 1_000_000
        with self._lock:
            if self._closed:
                raise BudgetReached("Stopped by you")
            if self.spent + self._reserved + amount > self.limit:
                raise BudgetReached(
                    f"Stopped at ${self.spent:.2f} of the ${self.limit:.2f} cap. "
                    f"The next request could cost up to ${amount:.2f}."
                )
            self._reserved += amount
        return amount

    def close(self) -> None:
        """Let requests in the air land, and send no more."""
        self._closed = True

    def settle(self, reserved: float, actual: float) -> None:
        with self._lock:
            self._reserved -= reserved
            self.spent += actual


class Claude:
    """Sends requests. The address is not an option on the command line or in the environment, so
    a scored run can only ever talk to the real API."""

    def __init__(
        self,
        key: str,
        budget: Budget,
        address: str = API,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if not key:
            raise ApiError("No API key")
        self._key = key
        self.budget = budget
        self.address = address
        self._sleep = sleep

    def __repr__(self) -> str:
        return f"Claude({self.address})"  # Never the key.

    def create(self, body: dict) -> dict:
        """Returns {"message", "request_id", "seconds", "retries", "cost_usd"}."""
        if body["model"] not in PRICES:
            raise ApiError(f"No price is listed for {body['model']}, so its cost cannot be capped")
        reserved = self.budget.reserve(body["model"], body)
        started = time.monotonic()
        counted = reserved  # If the reply is lost, assume it was billed.
        try:
            message, request_id, retries = self._post(body)
            actual = cost(body["model"], message["usage"])
            lost = sum(problem.startswith("network") for problem in retries)
            counted = actual + lost * reserved
        finally:
            self.budget.settle(reserved, counted)
        return {
            "message": message,
            "request_id": request_id,
            "seconds": round(time.monotonic() - started, 2),
            "retries": retries,
            "cost_usd": round(actual, 6),
        }

    def _post(self, body: dict) -> tuple[dict, str, list[str]]:
        request = urllib.request.Request(
            f"{self.address}/v1/messages",
            data=json.dumps(body).encode(),
            headers={
                "x-api-key": self._key,
                "anthropic-version": VERSION,
                "content-type": "application/json",
            },
        )
        retries: list[str] = []
        while True:
            wait = min(2.0 ** len(retries), 30.0)
            try:
                with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
                    return json.load(response), response.headers.get("request-id", ""), retries
            except urllib.error.HTTPError as error:
                problem, again, after = explain(error)
                wait = max(wait, after)
            except (urllib.error.URLError, http.client.HTTPException, OSError) as error:
                reason = getattr(error, "reason", error)
                if isinstance(reason, ssl.SSLCertVerificationError):
                    raise ApiError(
                        "Python could not verify the API's certificate. On a Mac with Python from "
                        "python.org, run 'Install Certificates.command' in its Applications folder."
                    ) from None
                kind = "timed out" if isinstance(reason, socket.timeout) else str(reason)
                problem, again = f"network: {kind}", True
            if not again or len(retries) + 1 >= TRIES:
                tries = f" after {len(retries) + 1} tries" if retries else ""
                raise ApiError(f"{problem}{tries}")
            retries.append(problem)
            self._sleep(wait)


def explain(error: urllib.error.HTTPError) -> tuple[str, bool, float]:
    """What went wrong, whether to try again, and how many seconds to wait at least."""
    text = error.read().decode(errors="replace")
    try:
        details = json.loads(text)["error"]
        message = f"{details['type']}: {details['message']}"
    except (ValueError, KeyError, TypeError):
        message = text[:200]
    request_id = error.headers.get("request-id", "none")
    after = error.headers.get("retry-after", "")
    seconds = float(after) if after.replace(".", "", 1).isdigit() else 0.0
    # A 429 without a retry-after header is a spend limit. Waiting will not lift it.
    busy = error.code in (408, 409) or error.code >= 500 or (error.code == 429 and bool(after))
    told = error.headers.get("x-should-retry")
    again = told == "true" if told in ("true", "false") else busy
    return f"HTTP {error.code} {message} (request {request_id})", again, min(seconds, 120.0)

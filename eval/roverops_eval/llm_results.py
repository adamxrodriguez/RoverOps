"""Turns the traces of a finished held-out run into published results, or says why not."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

from .claude import API
from .scoreboard import HELDOUT, RESULTS, frozen_missions, summary

TOKENS = (
    "input_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
    "output_tokens",
)


class NotPublishable(Exception):
    """These traces do not support a score."""


def check(traces: list[dict], model: str) -> None:
    """Only a complete run by the named model, over the real API, from committed code."""
    for trace in traces:
        name, llm = trace["mission"], trace["llm"]
        if llm["endpoint"] != API:
            raise NotPublishable(f"{name}: the replies came from {llm['endpoint']}, not {API}")
        if not llm["calls"]:
            raise NotPublishable(f"{name}: the model was never asked anything")
        for call in llm["calls"]:
            if call["model"] != model and not call["model"].startswith(f"{model}-"):
                raise NotPublishable(f"{name}: {call['model']} answered, not {model}")
        if trace["code"].endswith("+uncommitted"):
            raise NotPublishable(f"{name}: flown with uncommitted code")
    if len({trace["llm"]["setup_sha256"] for trace in traces}) != 1:
        raise NotPublishable("The missions were flown with different settings")
    flown = sorted((trace["mission"], trace["mission_sha256"]) for trace in traces)
    if flown != frozen_missions(HELDOUT):
        raise NotPublishable(f"{len(flown)} flights do not match the frozen missions")


def results(folder: Path, model: str) -> dict:
    paths = [path for path in sorted(folder.glob("*.json")) if ".unfinished-" not in path.name]
    broken = [json.loads(path.read_text()) for path in folder.glob("*.unfinished-*.json")]
    traces = [json.loads(path.read_text()) for path in paths]
    check(traces, model)
    calls = [call for trace in traces for call in trace["llm"]["calls"]]
    tokens = Counter()
    for call in calls:
        tokens.update({kind: call["usage"].get(kind) or 0 for kind in TOKENS})
    return {
        "model": model,
        "answered_as": sorted({call["model"] for call in calls}),
        "effort": traces[0]["llm"]["setup"]["output_config"]["effort"],
        "setup_sha256": traces[0]["llm"]["setup_sha256"],
        "code": sorted({trace["code"] for trace in traces}),
        "started": min(trace["started"] for trace in traces),
        "ended": max(trace["ended"] for trace in traces),
        "requests": len(calls),
        "tokens": dict(tokens),
        "cost_usd": round(sum(trace["llm"]["cost_usd"] for trace in traces + broken), 2),
        # Flights that a network error, the cap or a person cut short, and that were flown again.
        "interrupted": sorted(trace["mission"] for trace in broken),
        "missions": [
            {
                **summary(trace),
                "cost_usd": trace["llm"]["cost_usd"],
                "trace_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
            for path, trace in zip(paths, traces, strict=True)
        ],
    }


def save(found: dict) -> Path:
    path = RESULTS.with_name(f"{found['model']}.json")
    path.write_text(json.dumps(found, indent=1) + "\n")
    return path

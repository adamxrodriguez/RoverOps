"""Puts a finished training run on the scoreboard, before and after together, whoever won.

python training/publish.py && python eval score --publish
"""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

import roverops_env  # noqa: F401 - Puts eval/ on the path.
from evaluate import WHEN, hash_folder
from roverops_eval.scoreboard import HELDOUT, RESULTS, frozen_missions, summary, table
from settings import MODELS, Settings, load, run_folder


class NotPublishable(Exception):
    """This run does not support a before and after."""


def check(flights: dict[str, list[dict]], trained: dict, adapter: str) -> None:
    if trained["smoke_test"]:
        raise NotPublishable("This was a smoke test")
    if trained["code"].endswith("+uncommitted"):
        raise NotPublishable("It was trained with uncommitted code")
    for when, traces in flights.items():
        flown = sorted((trace["mission"], trace["mission_sha256"]) for trace in traces)
        if flown != frozen_missions(HELDOUT):
            raise NotPublishable(f"{len(flown)} flights {when} training, not the frozen 60")
        for trace in traces:
            about = trace["small_model"]
            if about["when"] != when or about["adapter_sha256"] != adapter:
                raise NotPublishable(f"{trace['mission']} belongs to another run")
            if trace["code"].endswith("+uncommitted"):
                raise NotPublishable(f"{trace['mission']} was flown with uncommitted code")


def results(folder: Path) -> list[dict]:
    """One result file for before and one for after. There is no way to get only one."""
    settings = load(folder)
    trained = json.loads((folder / "training.json").read_text())
    paths = {when: sorted((folder / f"heldout-{when}").glob("*.json")) for when in WHEN}
    flights = {when: [json.loads(p.read_text()) for p in paths[when]] for when in WHEN}
    adapter = hash_folder(folder / "adapter")
    check(flights, trained, adapter)
    return [
        {
            "model": f"{settings.model}-{when}",
            "about": "Greedy decoding, with the tools in training/controls.py",
            "training": trained if when == "after" else None,
            "settings": asdict(settings),
            "adapter_sha256": adapter,
            "flown_with": flights[when][0]["small_model"]["versions"],
            "missions": [
                {**summary(trace), "trace_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                for path, trace in zip(paths[when], flights[when], strict=True)
            ],
        }
        for when in WHEN
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", choices=list(MODELS), default="qwen3-1.7b")
    options = parser.parse_args()
    try:
        found = results(run_folder(Settings(model=options.model)))
    except (NotPublishable, FileNotFoundError) as problem:
        raise SystemExit(f"Not published. {problem}") from None
    for order, each in enumerate(found, start=1):  # Numbered, so before comes first in the table.
        path = RESULTS.with_name(f"trained-{order}-{each['model']}.json")
        path.write_text(json.dumps(each, indent=1) + "\n")
        print(f"Wrote {path}")
    print(table([row for each in found for row in each["missions"]]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

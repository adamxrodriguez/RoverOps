"""Plays pilots against a folder of missions and publishes the results."""

from __future__ import annotations

import json
import subprocess
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from .client import ROOT
from .generate import TIERS
from .pilots import load
from .runner import fly

BASELINES = ("nothing", "straight", "planner", "reference")
HELDOUT = ROOT / "missions" / "heldout"
RESULTS = ROOT / "eval" / "results" / "baselines.json"
README = ROOT / "README.md"
START, END = "<!-- scoreboard:start -->", "<!-- scoreboard:end -->"


def code_version() -> str:
    """The commit that produced a trace, marked if the tree had uncommitted changes."""

    def git(*arguments: str) -> str:
        done = subprocess.run(
            ["git", *arguments], cwd=ROOT, capture_output=True, text=True, check=True
        )
        return done.stdout.strip()

    return git("rev-parse", "HEAD") + ("+uncommitted" if git("status", "--porcelain") else "")


def _fly(job: tuple[str, Path]) -> dict:
    name, mission = job
    return fly(load(name), mission)


def play(names: tuple[str, ...], missions: Path, traces: Path | None = None) -> list[dict]:
    """Every pilot on every mission. Any error stops the whole run: no result is better than
    a table with a hole that looks like a score."""
    paths = sorted(missions.glob("*.json"))
    if not paths:
        raise FileNotFoundError(f"No missions in {missions}")
    for name in names:
        load(name)  # Fail before flying anything if a pilot does not exist.
    jobs = [(name, path) for name in names for path in paths]
    with ProcessPoolExecutor() as pool:
        flown = list(pool.map(_fly, jobs))
    if traces:
        version = code_version()
        traces.mkdir(parents=True, exist_ok=True)
        for trace in flown:
            path = traces / f"{trace['pilot']}--{trace['mission']}.json"
            path.write_text(json.dumps({"code": version, **trace}, indent=1) + "\n")
    return [summary(trace) for trace in flown]


def summary(trace: dict) -> dict:
    result = trace["result"]
    return {
        "pilot": trace["pilot"],
        "pilot_version": trace["pilot_version"],
        "mission": trace["mission"],
        "mission_sha256": trace["mission_sha256"],
        "tier": trace["tier"],
        "success": result["success"],
        "failures": result["failures"],
        "turns": result["turns"],
    }


def table(rows: list[dict]) -> str:
    """A Markdown table of wins per tier, one column per pilot."""
    names = list(dict.fromkeys(row["pilot"] for row in rows))
    wins = Counter((row["pilot"], row["tier"]) for row in rows if row["success"])
    flown = Counter((row["pilot"], row["tier"]) for row in rows)
    lines = [
        "| Tier | "
        + " | ".join(name if "-" in name else name.capitalize() for name in names)
        + " |",
        "| --- |" + " ---: |" * len(names),
    ]
    for tier in sorted({row["tier"] for row in rows}):
        cells = [f"{wins[name, tier]}/{flown[name, tier]}" for name in names]
        lines.append(f"| {tier}. {TIERS[tier]} | " + " | ".join(cells) + " |")
    totals = [
        f"**{sum(wins[name, tier] for tier in TIERS)}/{sum(flown[name, tier] for tier in TIERS)}**"
        for name in names
    ]
    lines.append("| **All** | " + " | ".join(totals) + " |")
    return "\n".join(lines)


def frozen_missions(folder: Path) -> list[tuple[str, str]]:
    """The id and hash of every frozen mission."""
    lines = (folder / "SHA256SUMS").read_text().splitlines()
    return sorted((name.removesuffix(".json"), digest) for digest, name in map(str.split, lines))


def published_models() -> list[dict]:
    """Rows for every model with published results. These cannot be replayed for free, so check
    that they are at least about the missions in this folder."""
    rows = []
    for path in sorted(RESULTS.parent.glob("*.json")):
        if path == RESULTS:
            continue
        missions = json.loads(path.read_text())["missions"]
        flown = sorted((row["mission"], row["mission_sha256"]) for row in missions)
        if flown != frozen_missions(HELDOUT):
            raise ValueError(f"{path.name} is not about the current held-out missions")
        rows += missions
    return rows


def results_text(rows: list[dict]) -> str:
    return "[\n" + ",\n".join(json.dumps(row) for row in rows) + "\n]\n"


def readme_text(current: str, rows: list[dict]) -> str:
    before, rest = current.split(START)
    _, after = rest.split(END)
    return f"{before}{START}\n{table(rows)}\n{END}{after}"


def publish(rows: list[dict]) -> None:
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    RESULTS.write_text(results_text(rows))
    README.write_text(readme_text(README.read_text(), rows + published_models()))


def outdated(rows: list[dict]) -> list[str]:
    """Published files that these fresh results do not match."""
    readme = README.read_text()
    stale = []
    if not RESULTS.exists() or RESULTS.read_text() != results_text(rows):
        stale.append(str(RESULTS.relative_to(ROOT)))
    if readme != readme_text(readme, rows + published_models()):
        stale.append(str(README.relative_to(ROOT)))
    return stale

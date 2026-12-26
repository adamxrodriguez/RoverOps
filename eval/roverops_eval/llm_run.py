"""Flies a model on practice missions, then once on the held-out ones, and keeps every trace.

Practice missions are new ones made from training seeds. They are for finding out that something is
broken, and what a run costs, before the held-out missions are touched.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import UTC, datetime
from pathlib import Path

from .claude import Budget, Claude
from .client import ROOT
from .generate import TIERS, make_tier, write
from .pilots.llm import Llm
from .runner import fly
from .scoreboard import HELDOUT, code_version, summary

RUNS = ROOT / "traces" / "llm"
PRACTICE_SEED = 900_000  # Training seeds end at 999,999.


class NotAllowed(Exception):
    """The run would break a rule, so nothing was flown."""


def practice_missions() -> list[Path]:
    """One new mission per tier. Made on first use and kept."""
    folder = RUNS / "practice-missions"
    if not folder.exists():
        write(
            [mission for tier in TIERS for mission in make_tier(tier, 1, PRACTICE_SEED)[0]], folder
        )
    return sorted(folder.glob("*.json"))


def heldout_missions() -> list[Path]:
    """The frozen missions, after checking that they are still the frozen ones."""
    paths = []
    for line in (HELDOUT / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split()
        path = HELDOUT / name
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise NotAllowed(f"{name} is not the mission that was frozen")
        paths.append(path)
    return paths


def practice_folder(model: str, setup_sha256: str) -> Path:
    """One per setup, so changing the prompt means practicing again."""
    return RUNS / model / f"practice-{setup_sha256[:8]}"


def heldout_folder(model: str) -> Path:
    """One per model, whatever the prompt."""
    return RUNS / model / "heldout"


def load_traces(folder: Path) -> list[dict]:
    return [json.loads(path.read_text()) for path in sorted(folder.glob("*.json"))]


def finished(traces: list[dict]) -> list[dict]:
    return [trace for trace in traces if "result" in trace]


def check_practice(model: str, setup_sha256: str) -> None:
    flown = finished(load_traces(practice_folder(model, setup_sha256)))
    if {trace["tier"] for trace in flown} != set(TIERS):
        raise NotAllowed("Finish the practice missions with these exact settings first")


def check_heldout(model: str, setup_sha256: str) -> None:
    """The held-out missions get one run per model. A second try with a better prompt would be
    tuning on the test."""
    if code_version().endswith("+uncommitted"):
        raise NotAllowed("Commit your changes first, so the logs can name the code that flew")
    check_practice(model, setup_sha256)
    for trace in load_traces(heldout_folder(model)):
        if trace["llm"]["setup_sha256"] != setup_sha256:
            raise NotAllowed(f"{model} already flew held-out missions with other settings")


def fly_one(
    claude: Claude, model: str, effort: str, mission: Path, folder: Path, code: str
) -> dict:
    """Fly a mission and save its trace. A run that breaks off is saved too, under its own name."""
    pilot = Llm(claude, model, effort)
    trace = {"code": code, "started": datetime.now(UTC).isoformat(timespec="seconds")}
    path = folder / f"{mission.stem}.json"
    try:
        trace |= fly(pilot, mission)
    except BaseException as error:
        tries = len(list(folder.glob(f"{mission.stem}.unfinished-*.json")))
        path = folder / f"{mission.stem}.unfinished-{tries + 1}.json"
        trace |= {"mission": mission.stem, "stopped_by": f"{type(error).__name__}: {error}"}
        raise
    finally:
        trace |= {
            "ended": datetime.now(UTC).isoformat(timespec="seconds"),
            "llm": pilot.record(),
        }
        # Write, then rename, so a file with a final name is always complete.
        draft = path.with_suffix(".tmp")
        draft.write_text(json.dumps(trace, indent=1) + "\n")
        draft.rename(path)
    return trace


def run(
    claude: Claude,
    model: str,
    effort: str,
    missions: list[Path],
    folder: Path,
    workers: int = 4,
    say: Callable[[str], None] = lambda text: print(f"{text}\n", end="", flush=True),
) -> list[dict]:
    """Fly the missions that have no result yet. After any error, no new mission starts."""
    folder.mkdir(parents=True, exist_ok=True)
    code = code_version()
    left = [mission for mission in missions if not (folder / f"{mission.stem}.json").exists()]
    if len(left) < len(missions):
        say(f"{len(missions) - len(left)} of {len(missions)} are already done.")

    halt = threading.Event()

    def job(mission: Path) -> None:
        if halt.is_set():
            return
        try:
            trace = fly_one(claude, model, effort, mission, folder, code)
        except BaseException:
            halt.set()
            raise
        row = summary(trace)
        outcome = "success" if row["success"] else ", ".join(row["failures"])
        say(
            f"{row['mission']:16} {outcome}  ({row['turns']} turns, "
            f"${trace['llm']['cost_usd']:.2f}, ${claude.budget.spent:.2f} so far)"
        )

    with ThreadPoolExecutor(workers) as pool:
        jobs = [pool.submit(job, mission) for mission in left]
        try:
            wait(jobs)
        except KeyboardInterrupt:
            halt.set()
            claude.budget.close()
            raise
    for each in jobs:
        each.result()  # Raises what stopped the run.
    return finished(load_traces(folder))


def spent(folder: Path) -> float:
    return sum(trace["llm"]["cost_usd"] for trace in load_traces(folder))


def budget(limit: float, folder: Path) -> Budget:
    """The cap covers the whole run, including money spent before it was interrupted."""
    return Budget(limit, spent=spent(folder))


def heldout_estimate(practice: list[dict]) -> float:
    """What the held-out run should cost: ten missions per tier at the practice price."""
    cost = {tier: [] for tier in TIERS}
    for trace in practice:
        cost[trace["tier"]].append(trace["llm"]["cost_usd"])
    return sum(10 * sum(each) / len(each) for each in cost.values())

"""python3 eval fly --pilot planner missions/examples/*.json"""

from __future__ import annotations

import argparse
import math
import os
from getpass import getpass
from pathlib import Path

from . import llm_results, llm_run
from .claude import PRICES, ApiError, BudgetReached, Claude
from .generate import TIERS, make_tier, write
from .pilots import load
from .pilots.llm import Llm
from .runner import fly
from .scoreboard import BASELINES, HELDOUT, outdated, play, publish, summary, table


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 eval", description="Fly graded missions.")
    commands = parser.add_subparsers(required=True)
    one = commands.add_parser("fly", help="fly missions with one pilot and print each result")
    one.add_argument("--pilot", required=True)
    one.add_argument("missions", nargs="+", type=Path)
    one.set_defaults(run=run_fly)
    make = commands.add_parser("generate", help="make new missions from seeds")
    make.add_argument("--first-seed", type=int, required=True)
    make.add_argument("--per-tier", type=int, default=10)
    make.add_argument("--out", type=Path, required=True)
    make.set_defaults(run=run_generate)
    score = commands.add_parser("score", help="play the baselines on the held-out missions")
    score.add_argument("--missions", type=Path, default=HELDOUT)
    score.add_argument("--pilots", nargs="+", default=list(BASELINES))
    score.add_argument("--traces", type=Path, help="keep the full conversation of every run here")
    action = score.add_mutually_exclusive_group()
    action.add_argument("--publish", action="store_true", help="update the README and results")
    action.add_argument("--check", action="store_true", help="fail if the README is out of date")
    score.set_defaults(run=run_score)
    model = commands.add_parser("llm", help="fly missions with a Claude model. Costs money")
    model.add_argument("part", choices=["practice", "heldout", "publish"])
    model.add_argument("--model", choices=list(PRICES), default="claude-opus-5-6")
    model.add_argument("--effort", choices=["low", "medium", "high"], default="medium")
    model.add_argument("--cap", type=float, help="most dollars to spend (practice: 10)")
    model.add_argument("--workers", type=int, default=4, help="missions in the air at once")
    model.set_defaults(run=run_llm)
    options = parser.parse_args(arguments)
    return options.run(options)


def run_fly(options: argparse.Namespace) -> int:
    pilot = load(options.pilot)
    for path in options.missions:
        result = fly(pilot, path)["result"]
        outcome = "success" if result["success"] else ", ".join(result["failures"])
        print(
            f"{path.stem:28} {outcome}  "
            f"({result['turns']} turns, {result['time_s']:.0f} s, "
            f"{result['true_battery_percent']:.0f} % left)"
        )
    return 0


def run_generate(options: argparse.Namespace) -> int:
    missions = []
    for tier, name in TIERS.items():
        made, dropped = make_tier(tier, options.per_tier, options.first_seed)
        missions += made
        reasons = "; ".join(f"{count}x {reason}" for reason, count in dropped.items())
        print(f"Tier {tier}, {name}: kept {len(made)}, dropped {dropped.total()}  {reasons}")
    write(missions, options.out)
    return 0


def run_score(options: argparse.Namespace) -> int:
    published = options.missions == HELDOUT and tuple(options.pilots) == BASELINES
    if (options.publish or options.check) and not published:
        raise SystemExit("--publish and --check need every baseline on the held-out missions")
    rows = play(tuple(options.pilots), options.missions, options.traces)
    print(table(rows))
    if options.publish:
        publish(rows)
    if options.check and (stale := outdated(rows)):
        print(f"\nOut of date: {', '.join(stale)}. Run: python3 eval score --publish")
        return 1
    return 0


def run_llm(options: argparse.Namespace) -> int:
    model, effort = options.model, options.effort
    practice = options.part == "practice"
    if options.part == "publish":
        return publish_llm(model)
    if options.cap is None and not practice:
        raise SystemExit("Set the most you want to spend, like --cap 50")
    setup = Llm(None, model, effort).setup_sha256()
    try:
        if practice:
            missions = llm_run.practice_missions()
            folder = llm_run.practice_folder(model, setup)
        else:
            llm_run.check_heldout(model, setup)
            missions = llm_run.heldout_missions()
            folder = llm_run.heldout_folder(model)
        claude = Claude(api_key(), llm_run.budget(options.cap or 10.0, folder))
        flown = llm_run.run(claude, model, effort, missions, folder, options.workers)
    except (llm_run.NotAllowed, FileNotFoundError) as problem:
        raise SystemExit(str(problem)) from None
    except (ApiError, BudgetReached, KeyboardInterrupt) as stop:
        raise SystemExit(
            f"\nStopped. {stop}\n"
            "Finished missions are saved. Run the same command again to fly the rest."
        ) from None
    print(f"\n{table([summary(trace) for trace in flown])}")
    print(f"\nCost: ${llm_run.spent(folder):.2f}. Full logs: {folder}")
    if practice:
        estimate = llm_run.heldout_estimate(flown)
        print(
            f"\nGoing by these, the 60 held-out missions would cost about ${estimate:.0f}.\n"
            f"They can be flown once: python3 eval llm heldout --model {model} "
            f"--effort {effort} --cap {math.ceil(estimate * 1.5)}"
        )
    else:
        print(f"\nTo publish: python3 eval llm publish --model {model}")
    return 0


def publish_llm(model: str) -> int:
    try:
        found = llm_results.results(llm_run.heldout_folder(model), model)
    except llm_results.NotPublishable as problem:
        raise SystemExit(f"Not published. {problem}") from None
    print(f"Wrote {llm_results.save(found)}. Now run: python3 eval score --publish")
    return 0


def api_key() -> str:
    """From the environment, or typed in without showing it. It is never saved."""
    key = os.environ.get("ANTHROPIC_API_KEY") or getpass("Anthropic API key (hidden): ")
    return key.strip()

"""python3 eval fly --pilot planner missions/examples/*.json"""

from __future__ import annotations

import argparse
from pathlib import Path

from .generate import TIERS, make_tier, write
from .pilots import load
from .runner import fly
from .scoreboard import BASELINES, HELDOUT, outdated, play, publish, table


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

"""python3 eval fly --pilot straight missions/examples/*.json"""

from __future__ import annotations

import argparse
from pathlib import Path

from .pilots import load
from .runner import fly


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 eval", description="Fly graded missions.")
    commands = parser.add_subparsers(required=True)
    one = commands.add_parser("fly", help="fly missions with one pilot and print each result")
    one.add_argument("--pilot", required=True)
    one.add_argument("missions", nargs="+", type=Path)
    one.set_defaults(run=run_fly)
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

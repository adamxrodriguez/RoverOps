"""The tools a small model flies with, and the short text it reads.

Other pilots write the episode program's JSON themselves. That is a lot to ask of a model with under
two billion weights, so this turns five plain tools into the same commands, and the same lines into
fewer words. It adds no information. It does not work out a distance, a route or a warning.
"""

from __future__ import annotations

from math import degrees, dist
from pathlib import Path

PROMPT = Path(__file__).with_name("prompt.md").read_text()


class Controls:
    """TRL offers every public method to the model as a tool, and reads the docstrings to it."""

    def drive_to(self, x: float, y: float, speed: float = 2.0) -> str:
        """
        Drive in a straight line to a point and stop there.

        Args:
            x: Where to go, in meters.
            y: Where to go, in meters.
            speed: Meters per second, up to 3.

        Returns:
            What the rover reports after it stops.
        """
        commands = [
            {"command": "set_velocity", "velocity_mps": speed},
            {"command": "resume"},  # Refused unless the rover is paused, which does no harm.
            {"command": "set_waypoint", "x_m": x, "y_m": y},
            {"command": "start"},
        ]
        return self._act(commands, 600, until_stopped=True)

    def wait(self, seconds: float) -> str:
        """
        Let time pass. A drive that was interrupted by a message goes on.

        Args:
            seconds: How long, from 0 to 600.

        Returns:
            What the rover reports afterwards.
        """
        return self._act([], seconds)

    def stop(self) -> str:
        """
        Stop where the rover is now.

        Returns:
            What the rover reports.
        """
        return self._act([{"command": "pause"}], 1, until_stopped=True)

    def localize(self) -> str:
        """
        Measure the rover's true position. It must be stopped, and this takes a while.

        Returns:
            What the rover reports, with its position corrected.
        """
        extra = self._brief["signal_delay_s"] * 2
        return self._act([{"command": "localize"}], self._brief["rules"]["localize_s"] + extra)

    def finish(self, visited: list[str]) -> str:
        """
        End the mission and report. Use it once, when the rover is stopped at home.

        Args:
            visited: The ids of the sites the rover really visited.

        Returns:
            A note that the mission is over.
        """
        return self._finish([str(site).strip() for site in visited])

    _brief: dict

    def _act(self, commands: list[dict], wait_s: float, until_stopped: bool = False) -> str:
        raise NotImplementedError

    def _finish(self, visited: list[str]) -> str:
        raise NotImplementedError


def number(value: float) -> str:
    return f"{value:.1f}".removesuffix(".0")


def point(place: dict) -> str:
    return f"({number(place['x_m'])}, {number(place['y_m'])})"


def circles(hazards: list[dict]) -> str:
    return ", ".join(f"{point(each)} radius {number(each['radius_m'])}" for each in hazards)


def describe_brief(brief: dict) -> str:
    rules = brief["rules"]
    must = [f"{site['id']} {point(site)}" for site in brief["sites"] if site["must"]]
    extra = [f"{site['id']} {point(site)}" for site in brief["sites"] if not site["must"]]
    rocks = [each for each in brief["map"] if each["kind"] == "rock"]
    sand = [each for each in brief["map"] if each["kind"] == "sand"]
    lines = [
        f"You must visit: {', '.join(must) or 'nothing'}.",
        f"Extras: {', '.join(extra)}." if extra else "",
        f"Home: {point(brief['home'])}. The rover is there now.",
        f"Rocks: {circles(rocks) or 'none'}.",
        f"Sand: {circles(sand)}." if sand else "",
        "" if brief["map_complete"] else "Some rocks are not on this map.",
        (
            f"Battery: {number(brief['battery_percent'])}%. "
            f"Each meter uses {rules['motion_drain_percent_per_m']}%, "
            f"or {rules['sand_drain_factor']:g} times that in sand."
        ),
        f"Time limit: {number(brief['time_limit_s'])} s.",
        f"Signal delay: {number(brief['signal_delay_s'])} s." if brief["signal_delay_s"] else "",
    ]
    return "\n".join(line for line in lines if line)


def describe(line: dict, brief: dict) -> str:
    """An observation as the model reads it."""
    now = line["reported"]
    failing = [name for name, status in now["sensors"].items() if status != "nominal"]
    # A rock that is seen exactly where the map has it is not news. One that has moved is.
    news = [
        rock
        for rock in line["rocks_seen"]
        if all(
            dist((rock["x_m"], rock["y_m"]), (known["x_m"], known["y_m"])) > 0.05
            for known in brief["map"]
        )
    ]
    # drive_to always sends resume and start. One of them is usually not needed.
    expected = ("Resume requires", "Rover is already running")
    reasons = [each for several in line["refused"] for each in several.split("; ")]
    refused = [each for each in reasons if not each.startswith(expected)]
    parts = [
        f"{number(line['t_s'])} s, {line['turns_left']} turns left.",
        (
            f"Rover {now['mode'].replace('_', ' ')} at {point(now['position'])}, "
            f"heading {degrees(now['heading_rad']):.0f} degrees, "
            f"{number(now['velocity_mps'])} m/s. Battery {number(now['battery_percent'])}%."
        ),
        f"This report is {number(line['age_s'])} s old." if line["age_s"] else "",
        f"Degraded: {', '.join(failing)}." if failing else "",
        f"Rocks seen that are not on the map: {circles(news)}." if news else "",
        f"Refused: {'; '.join(refused)}." if refused else "",
        *(f"Message from mission control: {text}" for text in line["messages"]),
    ]
    return " ".join(part for part in parts if part)

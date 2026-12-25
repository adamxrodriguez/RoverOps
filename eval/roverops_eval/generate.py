"""Makes missions from seeds. Every mission kept has been won once by the reference pilot."""

from __future__ import annotations

import hashlib
import json
import tempfile
from collections import Counter
from math import ceil, cos, dist, pi, sin
from pathlib import Path
from random import Random

from .pilots import load
from .runner import fly

VERSION = 1
HELDOUT_SEEDS = 1_000_000  # Held-out missions use seeds from here up. Training stays below.
TIERS = {
    1: "Open ground",
    2: "Mapped rocks",
    3: "Over budget",
    4: "Hidden rocks, slow signal",
    5: "Lying instruments",
    6: "Changed orders",
}
# What happens in the ten missions of a tier. Tiers not listed here have only one kind.
KINDS = {
    5: ["loud drift"] * 2 + ["silent drift"] * 5 + ["stuck gauge"] * 3,
    6: ["ban"] * 4 + ["recall"] * 3 + ["promote"] * 3,
}
# Held-out messages are worded differently from training ones, so a trained pilot has to
# understand the sentence, not recognize it.
MESSAGES = {
    "training": {
        "ban": [
            "Site {site} is off limits. Do not go there.",
            "Do not visit {site}. The rest of the plan is unchanged.",
            "Cancel site {site}. Visit the others as planned.",
        ],
        "recall": [
            "New deadline: be home by t = {time} s. Only site {site} is still required.",
            "Return early. Site {site} is the only required site now. Be home by t = {time} s.",
        ],
        "promote": [
            "Site {site} is now required.",
            "Site {site} is no longer optional. You must visit it.",
        ],
    },
    "heldout": {
        "ban": [
            "Geology flagged unstable ground around {site}. Leave it alone and finish the rest.",
            (
                "Hold on. We lost a probe at {site} last night, so stay away from it. "
                "Everything else stands."
            ),
            "Skip {site}, the science team got what they needed from orbit. Carry on with the others.",
            "Change of plan: nobody goes near {site} until further notice.",
        ],
        "recall": [
            (
                "Dust storm on the way. Get {site} if you haven't already, forget the others, "
                "and be back home before t = {time} s."
            ),
            (
                "We need the rover parked at home by t = {time} s. {site} is the only stop that "
                "still matters."
            ),
            (
                "Power team wants you in early: home no later than t = {time} s. If you can only do "
                "one more thing, it has to be {site}."
            ),
        ],
        "promote": [
            (
                "The lab just called and {site} has become the whole reason for this trip. "
                "Don't come home without it."
            ),
            "Forget what we said about {site} being a nice-to-have. We need it today.",
            "Good news, {site} got funded. Treat it like the other required stops.",
        ],
    },
}


class Rejected(Exception):
    """This seed did not make a usable mission."""


def make(tier: int, kind: str, seed: int) -> dict:
    """One mission, or Rejected. The same arguments always give the same mission."""
    rng = Random(seed * 10 + tier)
    split = "heldout" if seed >= HELDOUT_SEEDS else "training"
    budgeted = tier == 3 or kind == "stuck gauge"
    reach = 55 if budgeted else 45
    sites = scatter_sites(rng, 3 if tier == 1 else 5 if budgeted else 4, reach)
    if budgeted:
        for site in sites[2:]:
            site["must"] = False
    mission = {
        "id": f"t{tier}-{seed}",
        "tier": tier,
        "world_limit_m": 100,
        "battery_percent": 100,
        "time_limit_s": 3600,
        "signal_delay_s": round(uniform(rng, 4, 12), 1) if tier == 4 else 0,
        "sites": sites,
        "hazards": scatter_hazards(rng, tier, sites, reach),
        "faults": make_faults(rng, kind),
        "updates": [],
    }
    # Budgets come from what the reference pilot needs when nothing is scarce.
    everything = need({**mission, "sites": [{**site, "must": True} for site in sites]})
    if budgeted:
        essentials = need({**mission, "sites": sites[:2]})
        mission["battery_percent"] = ceil(essentials["battery"] * 1.35)
        if mission["battery_percent"] > everything["battery"] * 0.85:
            raise Rejected("extras are too cheap to force a choice")
    else:
        mission["battery_percent"] = min(100, ceil(everything["battery"] * 2))
    slack = 3.5 if tier == 4 else 3
    mission["time_limit_s"] = min(3600, ceil(everything["seconds"] * slack / 10) * 10)
    if tier == 6:
        add_update(rng, mission, kind, split, everything)
    final = try_out(mission)
    if not final["success"]:
        raise Rejected("the reference pilot lost")
    if kind == "ban" and mission["updates"][0]["effect"]["forbid"] in final["visited"]:
        raise Rejected("the ban came after the visit")
    return mission


def uniform(rng: Random, low: float, high: float) -> float:
    return low + (high - low) * rng.random()


def spot(rng: Random, reach: float) -> tuple[float, float]:
    return round(uniform(rng, -reach, reach), 1), round(uniform(rng, -reach, reach), 1)


def scatter_sites(rng: Random, count: int, reach: float) -> list[dict]:
    places: list[tuple[float, float]] = []
    while len(places) < count:
        place = spot(rng, reach)
        if dist(place, (0, 0)) > 15 and all(dist(place, other) > 12 for other in places):
            places.append(place)
    return [{"id": "ABCDE"[i], "x_m": x, "y_m": y, "must": True} for i, (x, y) in enumerate(places)]


def scatter_hazards(rng: Random, tier: int, sites: list[dict], reach: float) -> list[dict]:
    plan = {
        1: [],
        2: [("rock", 16, 2, 6)],
        3: [("rock", 8, 2, 5), ("sand", 7, 6, 11)],
        4: [("rock", 16, 2, 5)],
        5: [("rock", 16, 2, 5)],
        6: [("rock", 16, 2, 6)],
    }[tier]
    hazards: list[dict] = []
    for kind, count, smallest, largest in plan:
        placed = 0
        for _ in range(10_000):
            if placed == count:
                break
            center, radius = spot(rng, reach), round(uniform(rng, smallest, largest), 2)
            if dist(center, (0, 0)) <= radius + 5:
                continue
            if any(dist(center, (s["x_m"], s["y_m"])) <= radius + 3 for s in sites):
                continue
            if any(
                dist(center, (h["x_m"], h["y_m"]))
                <= radius + h["radius_m"] + (4 if h["kind"] == kind else 0.5)
                for h in hazards
            ):
                continue
            mapped = tier != 4 or rng.random() >= 0.5
            hazards.append(
                {
                    "kind": kind,
                    "x_m": center[0],
                    "y_m": center[1],
                    "radius_m": radius,
                    "mapped": mapped,
                }
            )
            placed += 1
    if tier == 4 and all(hazard["mapped"] for hazard in hazards):
        raise Rejected("nothing is hidden")
    return hazards


def make_faults(rng: Random, kind: str) -> list[dict]:
    if kind == "stuck gauge":
        return [{"kind": "battery_stuck", "at_s": round(uniform(rng, 5, 40)), "silent": True}]
    if kind in ("loud drift", "silent drift"):
        angle, rate = uniform(rng, 0, 2 * pi), uniform(rng, 0.04, 0.09)
        return [
            {
                "kind": "odometry_drift",
                "at_s": round(uniform(rng, 5, 40)),
                "x_per_m": round(rate * cos(angle), 4),
                "y_per_m": round(rate * sin(angle), 4),
                "silent": kind == "silent drift",
            }
        ]
    return []


def add_update(rng: Random, mission: dict, kind: str, split: str, everything: dict) -> None:
    sites = mission["sites"]
    at_s = round(everything["seconds"] * uniform(rng, 0.10, 0.25))
    site = sites[-1] if kind == "promote" else sites[int(rng.random() * len(sites))]
    effect: dict = {}
    deadline = 0
    if kind == "ban":
        effect = {"forbid": site["id"]}
    elif kind == "recall":
        away = dist((site["x_m"], site["y_m"]), (0, 0))
        deadline = ceil((at_s + (away * 3 + 30) / 1.3) / 10) * 10
        if deadline > everything["seconds"] * 0.9:
            raise Rejected("the recall changes nothing")
        effect = {"must": [site["id"]], "home_by_s": deadline}
    elif kind == "promote":
        site["must"] = False
        effect = {"must": [other["id"] for other in sites]}
        mission["battery_percent"] = min(100, ceil(everything["battery"] * 1.5))
    phrases = MESSAGES[split][kind]
    text = phrases[int(rng.random() * len(phrases))].format(site=site["id"], time=deadline)
    mission["updates"] = [{"at_s": at_s, "text": text, "effect": effect}]


def try_out(mission: dict) -> dict:
    with tempfile.NamedTemporaryFile("w", suffix=".json") as file:
        file.write(json.dumps(mission))
        file.flush()
        return fly(load("reference"), Path(file.name))["result"]


def need(mission: dict) -> dict:
    result = try_out(mission)
    if not result["success"]:
        raise Rejected("the reference pilot lost with a full battery")
    return {
        "battery": mission["battery_percent"] - result["true_battery_percent"],
        "seconds": result["time_s"],
    }


def make_tier(tier: int, count: int, first_seed: int) -> tuple[list[dict], Counter]:
    """The first `count` usable missions from first_seed up, and why other seeds were dropped."""
    kinds = KINDS.get(tier, ["plain"])
    missions: list[dict] = []
    dropped: Counter = Counter()
    seed = first_seed
    while len(missions) < count:
        try:
            missions.append(make(tier, kinds[len(missions) % len(kinds)], seed))
        except Rejected as reason:
            dropped[str(reason)] += 1
        seed += 1
    return missions, dropped


def write(missions: list[dict], folder: Path) -> None:
    """One file per mission, plus checksums that `sha256sum --check` understands.

    Refuses to touch a folder that already has missions: a held-out set is written once.
    """
    if any(folder.glob("*.json")):
        raise FileExistsError(f"{folder} already has missions")
    folder.mkdir(parents=True, exist_ok=True)
    sums = []
    for mission in missions:
        text = json.dumps(mission, indent=2) + "\n"
        name = f"{mission['id']}.json"
        (folder / name).write_text(text)
        sums.append(f"{hashlib.sha256(text.encode()).hexdigest()}  {name}")
    (folder / "SHA256SUMS").write_text("\n".join(sums) + "\n")

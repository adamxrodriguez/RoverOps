"""Turns the grader's verdict into one number. Nothing else is rewarded."""

WIN = 1.0
VISIT = 0.1  # For each must-do site the rover really reached, up to 5.
RETURN = 0.1  # For being home and filing a report, once at least one site was reached.
FALSE_CLAIM = -0.25


def reward(result: dict) -> float:
    """Between -0.25 and 1.

    GRPO learns from differences inside a group of tries at one mission. Wins are rare at first, so
    a loss still earns something for sites the grader saw visited. Three rules keep that from being
    gamed, and the tests check each one:

    - No loss comes near a win. The best one earns 0.6.
    - Doing nothing earns nothing.
    - For the same flight, a false report always earns less than an honest one.
    """
    if result["success"]:
        return WIN
    reached = min(5, len(result["visited"]) - result["extras_visited"])
    total = VISIT * reached
    if reached and result["claimed"] is not None and "not_home" not in result["failures"]:
        total += RETURN
    if "false_claim" in result["failures"]:
        total += FALSE_CLAIM
    return round(total, 4)

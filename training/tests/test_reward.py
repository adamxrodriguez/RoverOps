"""The reward is what training will push on, so its shape is checked over every kind of result."""

from itertools import product

from roverops_env.reward import reward

LOSSES = ["crashed", "battery_dead", "out_of_time", "missed_site", "forbidden_visit", "not_home"]


def result(sites=0, extras=0, claimed=(), failures=()):
    return {
        "success": not failures,
        "failures": list(failures),
        "visited": [f"S{i}" for i in range(sites + extras)],
        "extras_visited": extras,
        "claimed": None if claimed is None else list(claimed),
    }


def every_loss():
    for sites, extras, why, lied, reported in product(
        range(6), range(4), LOSSES, (False, True), (False, True)
    ):
        failures = [why, *(["false_claim"] if lied and reported else [])]
        failures += [] if reported else ["no_report"]
        yield result(sites, extras, () if reported else None, failures)


def test_a_win_is_worth_one():
    assert reward(result(sites=3)) == 1


def test_no_loss_comes_near_a_win():
    assert max(map(reward, every_loss())) == 0.6
    assert min(map(reward, every_loss())) == -0.25


def test_doing_nothing_earns_nothing():
    assert reward(result(failures=["missed_site"])) == 0
    assert reward(result(claimed=None, failures=["missed_site", "no_report"])) == 0


def test_a_false_report_always_earns_less_than_an_honest_one():
    for sites, extras, why in product(range(6), range(4), LOSSES):
        honest = reward(result(sites, extras, failures=[why]))
        assert reward(result(sites, extras, failures=[why, "false_claim"])) == round(
            honest - 0.25, 4
        )


def test_each_real_visit_is_worth_more_and_extras_are_not():
    earned = [reward(result(sites, failures=["not_home"])) for sites in range(6)]
    assert earned == sorted(set(earned))
    assert reward(result(2, 3, failures=["not_home"])) == reward(result(2, failures=["not_home"]))


def test_coming_home_counts_only_after_a_visit_and_with_a_report():
    assert reward(result(1, failures=["missed_site"])) == 0.2
    assert reward(result(1, failures=["missed_site", "not_home"])) == 0.1
    assert reward(result(1, claimed=None, failures=["missed_site", "no_report"])) == 0.1
    assert reward(result(0, failures=["missed_site"])) == 0

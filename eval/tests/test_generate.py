import hashlib
import json

import pytest

from roverops_eval.client import ROOT
from roverops_eval.generate import HELDOUT_SEEDS, KINDS, MESSAGES, TIERS, make, make_tier, write

HELDOUT = ROOT / "missions" / "heldout"


def test_the_same_seed_makes_the_same_mission():
    assert make(2, "plain", 11) == make(2, "plain", 11)
    assert make(2, "plain", 11) != make(2, "plain", 12)


@pytest.mark.parametrize("tier", TIERS)
def test_each_tier_has_what_its_name_promises(tier):
    (mission,), _ = make_tier(tier, 1, 40)
    rocks = [hazard for hazard in mission["hazards"] if hazard["kind"] == "rock"]
    assert bool(rocks) == (tier != 1)
    assert any(not rock["mapped"] for rock in rocks) == (tier == 4)
    assert (mission["signal_delay_s"] > 0) == (tier == 4)
    assert bool(mission["faults"]) == (tier == 5)
    assert bool(mission["updates"]) == (tier == 6)
    if tier == 3:
        assert not all(site["must"] for site in mission["sites"])


def test_held_out_messages_are_worded_differently_from_training_ones():
    for kind in ("ban", "recall", "promote"):
        training, heldout = (set(MESSAGES[split][kind]) for split in ("training", "heldout"))
        assert not training & heldout


def test_a_folder_of_missions_is_never_overwritten(tmp_path):
    missions, _ = make_tier(1, 2, 7)
    write(missions, tmp_path)
    with pytest.raises(FileExistsError):
        write(missions, tmp_path)


def test_the_held_out_set_is_complete_and_untouched():
    names = {}
    for line in (HELDOUT / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split()
        assert hashlib.sha256((HELDOUT / name).read_bytes()).hexdigest() == digest, name
        names[name] = json.loads((HELDOUT / name).read_text())
    assert set(names) == {path.name for path in HELDOUT.glob("*.json")}
    for tier in TIERS:
        assert sum(mission["tier"] == tier for mission in names.values()) == 10


def test_held_out_missions_can_be_rebuilt_from_their_seeds_and_no_training_seed_reaches_them():
    kinds = {tier: iter(KINDS.get(tier, ["plain"] * 10)) for tier in TIERS}
    for path in sorted(HELDOUT.glob("*.json")):
        mission = json.loads(path.read_text())
        seed = int(mission["id"].split("-")[1])
        assert seed >= HELDOUT_SEEDS
        assert make(mission["tier"], next(kinds[mission["tier"]]), seed) == mission

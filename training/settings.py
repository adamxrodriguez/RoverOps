"""Everything a run is made of, in one place and saved with its results."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from roverops_env import ROOT
from roverops_eval.generate import HELDOUT_SEEDS, make_tier, write

RUNS = ROOT / "traces" / "training"

# Both have an Apache 2.0 license. The version is pinned so "before" stays the same model.
MODELS = {
    "qwen3-1.7b": ("Qwen/Qwen3-1.7B", "70d244cc86ccca08cf5af4e1e306ecf908b1ad5e"),
    "qwen3-0.6b": ("Qwen/Qwen3-0.6B", "c1899de289a04d12100db370d81485cdf75e47ca"),
}
TRAINING_SEED = 1_000
PRACTICE_SEED = 800_000  # Missions to look at while choosing settings. Never trained on.


@dataclass(frozen=True)
class Settings:
    """Starting values. None of them has been tuned."""

    model: str = "qwen3-1.7b"
    steps: int = 200
    missions_per_step: int = 4
    tries: int = 8  # At each mission. GRPO compares them with each other.
    tries_at_once: int = 8  # In the backward pass. Lower it if memory runs out.
    learning_rate: float = 5e-5
    lora_rank: int = 32
    max_completion_tokens: int = 3072  # All turns of a mission together, tool results included.
    max_tool_rounds: int = 30
    seed: int = 1
    # More of the easy tiers, where a beginner sometimes gets something right.
    missions: dict[int, int] = field(
        default_factory=lambda: {1: 64, 2: 64, 3: 32, 4: 32, 5: 32, 6: 32}
    )
    practice_per_tier: int = 2
    smoke_test: bool = False


SMOKE_TEST = Settings(
    model="qwen3-0.6b",
    steps=3,
    missions_per_step=1,
    tries=4,
    tries_at_once=1,
    lora_rank=4,
    max_completion_tokens=900,
    max_tool_rounds=8,
    missions={1: 3},
    practice_per_tier=0,
    smoke_test=True,
)


def run_folder(settings: Settings) -> Path:
    """One per model, so a second run at the held-out missions can be refused."""
    return RUNS / ("smoke-test" if settings.smoke_test else settings.model)


def save(settings: Settings, folder: Path) -> None:
    """Refuses to continue a run with other settings than it was started with."""
    text = json.dumps(asdict(settings), indent=1) + "\n"
    path = folder / "settings.json"
    if path.exists() and path.read_text() != text:
        raise SystemExit(f"{folder} was started with other settings. Move it away to start over.")
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def load(folder: Path) -> Settings:
    raw = json.loads((folder / "settings.json").read_text())
    return Settings(**{**raw, "missions": {int(k): v for k, v in raw["missions"].items()}})


def missions(folder: Path, counts: dict[int, int], first_seed: int) -> list[Path]:
    """New missions for this run, made once and kept with it."""
    if not folder.exists():
        made = [
            mission
            for tier, count in counts.items()
            for mission in make_tier(tier, count, first_seed)[0]
        ]
        assert all(int(mission["id"].split("-")[1]) < HELDOUT_SEEDS for mission in made)
        write(made, folder)
    return sorted(folder.glob("*.json"))


def versions() -> dict[str, str | None]:
    found = {}
    for name in ("torch", "transformers", "trl", "peft", "vllm", "openenv"):
        try:
            found[name] = version(name)
        except PackageNotFoundError:
            found[name] = None
    return found

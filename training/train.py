"""Trains a small open model on RoverOps missions with GRPO, through OpenEnv and TRL.

    python training/train.py                # The real run. Needs a GPU.
    python training/train.py --smoke-test   # Two tiny steps on a CPU, to see that the loop runs.

The model flies a mission several times. The grader scores every try, and training makes whatever
did better than the average try more likely. Only the model's own words are trained on, not the
rover's replies.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import torch
from datasets import Dataset
from peft import LoraConfig
from trl import GRPOConfig, GRPOTrainer

from controls import PROMPT, Controls, describe, describe_brief
from roverops_env import ROOT, RoverAction, RoverEnv
from roverops_eval.scoreboard import code_version
from settings import (
    MODELS,
    SMOKE_TEST,
    TRAINING_SEED,
    Settings,
    missions,
    run_folder,
    save,
    versions,
)

PORT = 8231
ADDRESS = f"http://127.0.0.1:{PORT}"


class Rover(Controls):
    """One rover on the environment server. TRL makes these and uses them again and again."""

    log: Path | None = None  # Every finished try goes here.

    def __init__(self) -> None:
        self._env = None

    def reset(self, mission: str, **_: object) -> str:
        if self._env is not None:
            self._env.close()
        self._env = RoverEnv(base_url=ADDRESS).sync()
        self._mission = mission
        self._reward: float | None = None
        self._actions: list[dict] = []
        self._brief = self._env.reset(mission=mission).observation.line
        return describe_brief(self._brief)

    def get_reward(self) -> float:
        """TRL asks once, after the last word. A model that stopped early never reported."""
        if self._reward is None:
            self._step(RoverAction(kind="give_up"))
        return self._reward

    def _act(self, commands: list[dict], wait_s: float, until_stopped: bool = False) -> str:
        return self._step(
            RoverAction(commands=commands, wait_s=wait_s, until_stopped=until_stopped)
        )

    def _finish(self, visited: list[str]) -> str:
        return self._step(RoverAction(kind="finish", visited=visited))

    def _step(self, action: RoverAction) -> str:
        if self._reward is not None:
            raise ValueError("The mission is over.")
        self._actions.append(action.model_dump(exclude_defaults=True))
        step = self._env.step(action)
        if step.done:
            self._reward = float(step.reward)
            if Rover.log is not None:
                entry = {
                    "mission": self._mission,
                    "reward": self._reward,
                    "actions": self._actions,
                }
                with Rover.log.open("a") as file:
                    file.write(json.dumps(entry | step.observation.metadata["result"]) + "\n")
            return "The mission is over."  # Not how it went. Pilots never hear that.
        line = step.observation.line
        if line["type"] == "error":
            raise ValueError(line["message"])
        return describe(line, self._brief)


@contextmanager
def server(folder: Path, sessions: int):
    """The environment server, for as long as training runs."""
    environment = {
        **os.environ,
        "PYTHONPATH": str(ROOT / "training"),
        "ROVEROPS_MISSIONS": str(folder),
        "MAX_CONCURRENT_ENVS": str(sessions),
    }
    command = ["uvicorn", "roverops_env.server.app:app", "--port", str(PORT)]
    process = subprocess.Popen(
        [sys.executable, "-m", *command, "--log-level", "warning"], env=environment
    )
    try:
        for _ in range(120):
            if process.poll() is not None:
                raise SystemExit("The environment server did not start")
            try:
                urllib.request.urlopen(f"{ADDRESS}/health", timeout=1).close()
                break
            except OSError:
                time.sleep(0.5)
        else:
            raise SystemExit("The environment server did not answer")
        yield
    finally:
        process.terminate()
        process.wait()


def config(settings: Settings, folder: Path) -> GRPOConfig:
    gpu = torch.cuda.is_available()
    fine = gpu and torch.cuda.is_bf16_supported()
    batch = settings.missions_per_step * settings.tries
    speed = {}
    if gpu:
        speed = {
            "use_vllm": True,
            "vllm_mode": "colocate",
            "vllm_gpu_memory_utilization": 0.4,
            "vllm_max_model_length": settings.max_completion_tokens + 2048,
            "gradient_checkpointing": True,
        }
    return GRPOConfig(
        output_dir=str(folder / "checkpoints"),
        max_steps=settings.steps,
        learning_rate=settings.learning_rate,
        lr_scheduler_type="constant_with_warmup",
        warmup_steps=min(5, settings.steps // 2),
        per_device_train_batch_size=settings.tries_at_once,
        gradient_accumulation_steps=batch // settings.tries_at_once,
        num_generations=settings.tries,
        max_completion_length=settings.max_completion_tokens,
        max_tool_calling_iterations=settings.max_tool_rounds,
        chat_template_kwargs={"enable_thinking": False},
        model_init_kwargs={
            "revision": MODELS[settings.model][1],
            "dtype": "bfloat16" if fine else "float16" if gpu else "float32",
        },
        bf16=fine,
        fp16=gpu and not fine,
        use_cpu=not gpu,
        save_steps=20,
        save_total_limit=2,
        logging_steps=1,
        report_to="none",
        seed=settings.seed,
        **speed,
    )


def room() -> int:
    """How many tries fit in one backward pass. The result is the same, only slower or faster."""
    if not torch.cuda.is_available():
        return 1
    memory = torch.cuda.get_device_properties(0).total_memory / 2**30
    return 8 if memory > 70 else 4 if memory > 40 else 2 if memory > 20 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--smoke-test", action="store_true")
    parser.add_argument("--model", choices=list(MODELS), default="qwen3-1.7b")
    parser.add_argument("--steps", type=int)
    parser.add_argument("--tries-at-once", type=int)
    options = parser.parse_args()
    settings = SMOKE_TEST if options.smoke_test else Settings(model=options.model)
    chosen = {"steps": options.steps, "tries_at_once": options.tries_at_once or room()}
    if not settings.smoke_test:
        settings = replace(settings, **{name: value for name, value in chosen.items() if value})
    if not settings.smoke_test and not torch.cuda.is_available():
        raise SystemExit("Training needs a GPU. To only check the loop, add --smoke-test")

    folder = run_folder(settings)
    if (folder / "adapter").exists():
        raise SystemExit(f"{folder} is already trained")
    save(settings, folder)
    paths = missions(folder / "missions", settings.missions, TRAINING_SEED)
    prompt = [{"role": "user", "content": PROMPT}]
    rows = [{"prompt": prompt, "mission": path.stem} for path in paths]
    Rover.log = folder / "tries.jsonl"
    started, code = datetime.now(UTC).isoformat(timespec="seconds"), code_version()
    batch = settings.missions_per_step * settings.tries
    with server(folder / "missions", sessions=batch * 2):
        trainer = GRPOTrainer(
            model=MODELS[settings.model][0],
            args=config(settings, folder),
            train_dataset=Dataset.from_list(rows).shuffle(seed=settings.seed),
            environment_factory=Rover,  # Its get_reward is the only reward.
            peft_config=LoraConfig(
                r=settings.lora_rank,
                lora_alpha=settings.lora_rank,
                target_modules="all-linear",
                task_type="CAUSAL_LM",
            ),
        )
        again = any((folder / "checkpoints").glob("checkpoint-*"))
        trainer.train(resume_from_checkpoint=again)
    record = {
        "smoke_test": settings.smoke_test,
        "base_model": MODELS[settings.model][0],
        "base_revision": MODELS[settings.model][1],
        "code": code,
        "started": started,
        "ended": datetime.now(UTC).isoformat(timespec="seconds"),
        "resumed": again,
        "device": torch.cuda.get_device_name() if torch.cuda.is_available() else "cpu",
        "versions": versions(),
        "steps": trainer.state.log_history,
    }
    (folder / "training.json").write_text(json.dumps(record, indent=1) + "\n")
    trainer.save_model(str(folder / "adapter"))  # Last, because it marks the run as finished.
    print(f"Trained. Everything is in {folder}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

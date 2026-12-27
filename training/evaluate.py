"""Flies missions with the small model as it was before training and as it is after.

    python training/evaluate.py practice   # Practice missions. As often as you like.
    python training/evaluate.py heldout    # The 60 held-out missions, before and after. Once.

Both versions get the same missions, prompt, tools and limits, and always say their most likely next
word. The held-out flights are the only ones that are ever published.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer
from trl.chat_template_utils import add_response_schema, get_training_chat_template, parse_response

import roverops_env  # noqa: F401 - Puts eval/ on the path.
from controls import PROMPT, Controls, describe, describe_brief
from roverops_eval.client import Episode, MissionOver, Refused
from roverops_eval.llm_run import heldout_missions
from roverops_eval.runner import fly
from roverops_eval.scoreboard import code_version, summary, table
from settings import (
    MODELS,
    PRACTICE_SEED,
    Settings,
    load,
    missions,
    run_folder,
    versions,
)

Generate = Callable[[list[list[int]], int], list[list[int]]]
WHEN = ("before", "after")


class EpisodeRover(Controls):
    """The training tools, connected to an episode without a server in between."""

    def __init__(self, episode: Episode):
        self._episode, self._brief = episode, episode.brief

    def _act(self, commands: list[dict], wait_s: float, until_stopped: bool = False) -> str:
        return describe(self._episode.act(commands, wait_s, until_stopped), self._brief)

    def _finish(self, visited: list[str]) -> str:
        raise MissionOver(self._episode.finish(visited))


class Together:
    """Lets missions that fly side by side share the GPU.

    Each flight asks for its next words and waits. Once every flight is waiting, the model answers
    all of them in one go.
    """

    def __init__(self, generate: Generate):
        self._generate = generate
        self._changed = threading.Condition()
        self._flying = 0
        self._waiting: list[dict] = []

    def __enter__(self) -> None:
        with self._changed:
            self._flying += 1

    def __exit__(self, *_: object) -> None:
        with self._changed:
            self._flying -= 1
            self._answer_if_all_wait()

    def ask(self, tokens: list[int], limit: int) -> list[int]:
        request = {"tokens": tokens, "limit": limit}
        with self._changed:
            self._waiting.append(request)
            self._answer_if_all_wait()
            while "answer" not in request:
                self._changed.wait()
        if isinstance(request["answer"], Exception):
            raise request["answer"]
        return request["answer"][:limit]

    def _answer_if_all_wait(self) -> None:
        if not self._waiting or len(self._waiting) < self._flying:
            return
        requests, self._waiting = self._waiting, []
        try:
            answers = self._generate(
                [request["tokens"] for request in requests],
                max(request["limit"] for request in requests),
            )
        except Exception as error:  # noqa: BLE001 - Every flight must hear of it, or wait forever.
            answers = [error] * len(requests)
        for request, answer in zip(requests, answers, strict=True):
            request["answer"] = answer
        self._changed.notify_all()


class SmallModel:
    """The pilot. It continues one text, token by token, in the same way training did."""

    version = "1"
    structured_updates = False

    def __init__(self, name: str, tokenizer, together: Together, settings: Settings):
        self.name = name
        self._tokenizer = tokenizer
        self._together = together
        self._settings = settings
        self.tokens: list[int] = []
        self.stopped = "said nothing more"

    def fly(self, episode: Episode) -> list[str]:
        rover = EpisodeRover(episode)
        tools = [
            getattr(rover, name)
            for name in sorted(dir(rover))
            if not name.startswith("_") and callable(getattr(rover, name))
        ]
        named = {tool.__name__: tool for tool in tools}
        first = [{"role": "user", "content": PROMPT + describe_brief(episode.brief)}]
        self.tokens = render(self._tokenizer, first, tools)
        start = len(self.tokens)
        for _ in range(self._settings.max_tool_rounds + 1):
            left = self._settings.max_completion_tokens - (len(self.tokens) - start)
            if left <= 0:
                self.stopped = "out of tokens"
                break
            words = self._together.ask(self.tokens, left)
            said = parse_response(self._tokenizer, words, prefix=self.tokens, tools=tools)
            self.tokens = self.tokens + words
            if not said.get("tool_calls"):
                break
            answers = [self._call(named, call["function"]) for call in said["tool_calls"]]
            self.tokens = self.tokens + answer_tokens(self._tokenizer, answers)
        else:
            self.stopped = "out of tool rounds"
        # It never reported, which is a failed mission.
        raise MissionOver(episode.give_up())

    def _call(self, named: dict, call: dict) -> dict:
        try:
            if call["name"] not in named:
                raise ValueError(f"Tool {call['name']} not found.")
            content = named[call["name"]](**call["arguments"])
        except MissionOver:
            self.stopped = "mission over"
            raise
        except (Refused, TypeError, ValueError) as error:
            content = str({"error": str(error)})  # Written the way TRL writes it in training.
        return {"role": "tool", "name": call["name"], "content": content}


def render(tokenizer, messages: list[dict], tools: list | None = None, reply: bool = True):
    return tokenizer.apply_chat_template(
        messages,
        tools=tools,
        add_generation_prompt=reply,
        chat_template=get_training_chat_template(tokenizer),
        enable_thinking=False,
        return_dict=False,
    )


def answer_tokens(tokenizer, answers: list[dict]) -> list[int]:
    """The tokens between a tool call and the model's next word. A test holds this to TRL's own."""
    call = {"type": "function", "function": {"name": answers[0]["name"], "arguments": {}}}
    before = [
        {"role": "user", "content": "x"},
        {"role": "assistant", "content": "", "tool_calls": [call]},
    ]
    start = render(tokenizer, before, reply=False)
    while not tokenizer.decode(start[-1:]).strip():
        start = start[:-1]  # The model stops before the line break that the template adds.
    return render(tokenizer, before + answers)[len(start) :]


def generator(model, tokenizer) -> Generate:
    def generate(prompts: list[list[int]], limit: int) -> list[list[int]]:
        longest = max(map(len, prompts))
        gaps = [longest - len(prompt) for prompt in prompts]
        pad = tokenizer.pad_token_id
        padded = [[pad] * gap + prompt for gap, prompt in zip(gaps, prompts, strict=True)]
        mask = [[0] * gap + [1] * (longest - gap) for gap in gaps]
        with torch.inference_mode():
            out = model.generate(
                input_ids=torch.tensor(padded, device=model.device),
                attention_mask=torch.tensor(mask, device=model.device),
                max_new_tokens=limit,
                do_sample=False,
                temperature=None,
                top_p=None,
                top_k=None,
                eos_token_id=tokenizer.eos_token_id,
                pad_token_id=pad,
            )
        answers = []
        for row in out[:, longest:].tolist():
            end = row.index(tokenizer.eos_token_id) + 1 if tokenizer.eos_token_id in row else None
            answers.append(row[:end])
        return answers

    return generate


def hash_folder(folder: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            digest.update(path.name.encode() + path.read_bytes())
    return digest.hexdigest()


def fly_all(
    when: str,
    paths: list[Path],
    folder: Path,
    settings: Settings,
    tokenizer,
    generate: Generate,
    about: dict,
    side_by_side: int,
) -> list[dict]:
    """Fly every mission that has no trace yet, and return all the traces."""
    folder.mkdir(parents=True, exist_ok=True)
    together = Together(generate)

    def one(path: Path) -> None:
        pilot = SmallModel(f"{settings.model}-{when}", tokenizer, together, settings)
        with together:
            trace = fly(pilot, path)
        trace |= {
            "code": about["code"],
            "ended": datetime.now(UTC).isoformat(timespec="seconds"),
            "small_model": {
                **about,
                "when": when,
                "stopped": pilot.stopped,
                "text": tokenizer.decode(pilot.tokens),
            },
        }
        draft = folder / f"{path.stem}.tmp"
        draft.write_text(json.dumps(trace, indent=1) + "\n")
        draft.rename(folder / f"{path.stem}.json")

    left = [path for path in paths if not (folder / f"{path.stem}.json").exists()]
    with ThreadPoolExecutor(side_by_side) as pool:
        list(pool.map(one, left))
    return [json.loads((folder / f"{path.stem}.json").read_text()) for path in paths]


def check_heldout(settings: Settings, folder: Path, about: dict) -> None:
    """The held-out missions get one look, after training is over and the code is committed."""
    if settings.smoke_test:
        raise SystemExit("A smoke test never flies held-out missions")
    if about["code"].endswith("+uncommitted"):
        raise SystemExit("Commit your changes first, so the logs can name the code that flew")
    for when in WHEN:
        for path in (folder / f"heldout-{when}").glob("*.json"):
            if (
                json.loads(path.read_text())["small_model"]["adapter_sha256"]
                != about["adapter_sha256"]
            ):
                raise SystemExit("The held-out missions were already flown with another adapter")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("part", choices=["practice", "heldout"])
    parser.add_argument("--model", choices=list(MODELS), default="qwen3-1.7b")
    parser.add_argument("--side-by-side", type=int, default=16, help="missions in one batch")
    options = parser.parse_args()
    folder = run_folder(Settings(model=options.model))
    if not (folder / "adapter").exists():
        raise SystemExit("Train the model first")
    settings = load(folder)
    trained = json.loads((folder / "training.json").read_text())
    about = {
        "base_model": trained["base_model"],
        "base_revision": trained["base_revision"],
        "adapter_sha256": hash_folder(folder / "adapter"),
        "code": code_version(),
        "versions": versions(),
        "smoke_test": settings.smoke_test,
    }
    if options.part == "heldout":
        check_heldout(settings, folder, about)
        paths = heldout_missions()
    else:
        counts = dict.fromkeys(settings.missions, settings.practice_per_tier)
        paths = missions(folder / "practice-missions", counts, PRACTICE_SEED)

    where = {"revision": about["base_revision"]}
    tokenizer = add_response_schema(AutoTokenizer.from_pretrained(about["base_model"], **where))
    gpu = torch.cuda.is_available()
    fine = gpu and torch.cuda.is_bf16_supported()
    model = AutoModelForCausalLM.from_pretrained(
        about["base_model"],
        dtype=torch.bfloat16 if fine else torch.float16 if gpu else torch.float32,
        device_map="cuda" if gpu else "cpu",
        **where,
    )
    model.eval()
    flights = []
    for when in WHEN:
        if when == "after":
            from peft import PeftModel

            model = PeftModel.from_pretrained(model, folder / "adapter").eval()
        flights += fly_all(
            when,
            paths,
            folder / f"{options.part}-{when}",
            settings,
            tokenizer,
            generator(model, tokenizer),
            about,
            options.side_by_side,
        )
    print(table([summary(flight) for flight in flights]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

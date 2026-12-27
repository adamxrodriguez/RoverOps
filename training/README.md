# Training a small model on RoverOps

Trains [Qwen3-1.7B](https://huggingface.co/Qwen/Qwen3-1.7B) (Apache 2.0) to fly RoverOps
missions with GRPO, using [OpenEnv](https://huggingface.co/docs/openenv) for the missions and
[TRL](https://huggingface.co/docs/trl) for the training loop.

**There are no results yet.** The loop has been run on a CPU for three steps with the 0.6B
model, as a smoke test. That shows it works and says nothing about whether it learns. The
GPU settings, vLLM included, have not been run.

## How it learns

1. The model gets a mission and flies it eight times.
2. The C++ grader scores every try by what really happened.
3. Training makes the tries that beat the group's average more likely.

| The grader saw | Reward |
| --- | ---: |
| Mission success | 1 |
| Each must-do site really visited, up to five | 0.1 |
| Home and reported, after at least one visit | 0.1 |
| A site in the report that was never visited | -0.25 |

The last three only count when the mission failed. No failure earns more than 0.6, doing
nothing earns nothing, and a false report always earns 0.25 less than an honest one for the
same flight.

## Run it

You need a Linux machine with an NVIDIA GPU, `git`, a C++ compiler and Python 3.11 or newer.

```sh
git clone --branch phase-2 https://github.com/adamxrodriguez/RoverOps && cd RoverOps
./training/run.sh            # Train, then fly practice missions before and after.
./training/run.sh heldout    # Once the practice flights look right: the 60 held-out ones.
```

Or without a machine of your own, on [Hugging Face Jobs](https://huggingface.co/docs/hub/en/jobs).
`--timeout` ends the job, and the bill, no matter what:

```sh
hf jobs run --flavor a100-large --timeout 4h --secrets HF_TOKEN python:3.12 bash -c \
  "git clone -q -b phase-2 https://github.com/adamxrodriguez/RoverOps && cd RoverOps && ./training/run.sh"
```

A free Colab T4 has little memory and can be cut off, so use the smaller model there:
`MODEL=qwen3-0.6b ./training/run.sh`. It continues from its last checkpoint if the files
are still there, or if `HF_TOKEN` is set.

Then `python training/publish.py && python eval score --publish` puts both columns in the
README.

## What keeps it honest

- Training uses seeds from 1,000 up, practice from 800,000, and the held-out missions start
  at 1,000,000. The server refuses to load a held-out mission.
- Before and after use the same prompt, tools, limits and way of choosing words.
- The held-out missions get one look per model, after training.
- Before and after are published together or not at all, whoever wins.
- Every try in training is logged with its actions and the grader's verdict. Every measured
  flight keeps its full text.

The small model does not fly quite like the others. It has five simple tools
([controls.py](controls.py)) in place of raw JSON commands, and reads short sentences. So its
two columns can be compared with each other, and only loosely with the rest of the table.

## Files

```text
roverops_env/     The OpenEnv environment: server, client, reward
controls.py       The five tools and the text the model reads
prompt.md         Its instructions
settings.py       Everything a run is made of
train.py          GRPO
evaluate.py       Flights before and after
publish.py        Results for the scoreboard
run.sh            All of it in order
```

`python -m pytest training` runs the tests. Those that need PyTorch and TRL are skipped when
those are missing, as they are on GitHub.

#!/usr/bin/env bash
# The whole experiment, on a Linux machine with an NVIDIA GPU.
#
#   ./training/run.sh            Train, then fly practice missions before and after.
#   ./training/run.sh heldout    The one look at the 60 held-out missions, before and after.
#
# Look at the practice flights before the second command. With HF_TOKEN set, everything is also
# kept in a private Hugging Face repository, and a machine that starts empty picks it up there.
set -euo pipefail

cd "$(dirname "$0")/.."
stage=${1:-train}
model=${MODEL:-qwen3-1.7b}
run=traces/training/$model
case $stage in train | heldout) ;; *) echo "Use train or heldout" >&2; exit 2 ;; esac
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader || [[ -e /dev/nvidia0 ]] || {
    echo "No NVIDIA GPU here" >&2
    exit 1
}

command -v cmake >/dev/null || python3 -m pip install --quiet cmake
./scripts/build.sh
python3 -m pip install --quiet -r training/requirements.txt

keep() { :; }
if [[ -n ${HF_TOKEN:-} ]]; then
    user=$(python3 -c 'from huggingface_hub import whoami; print(whoami()["name"])')
    repo=$user/roverops-$model-grpo
    hf repos create "$repo" --private --exist-ok >/dev/null
    hf download "$repo" --local-dir "$run" --quiet >/dev/null
    rm -rf "$run/.cache"
    keep() { hf upload "$repo" "$run" . --quiet >/dev/null || echo "Upload failed" >&2; }
    # A machine that is cut off should lose minutes, not the run.
    while sleep 600; do [[ -d $run ]] && keep; done &
    saver=$!
    trap 'pkill -P "$saver"; kill "$saver"; keep; echo "Kept in https://huggingface.co/$repo (private)"' EXIT
fi

if [[ $stage == train ]]; then
    [[ -d $run/adapter ]] || python3 training/train.py --model "$model"
    python3 training/evaluate.py practice --model "$model"
else
    python3 training/evaluate.py heldout --model "$model"
fi

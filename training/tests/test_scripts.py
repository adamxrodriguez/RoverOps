"""Runs each script the way a person does. pytest sets up the path by itself, which hides mistakes
that would otherwise show up after hours of paid training."""

import os
import subprocess
import sys

import pytest

from roverops_env import ROOT

pytest.importorskip("trl")


@pytest.mark.parametrize("script", ["train", "evaluate", "publish"])
def test_a_script_starts_on_its_own(script):
    clean = {name: value for name, value in os.environ.items() if name != "PYTHONPATH"}
    found = subprocess.run(
        [sys.executable, f"training/{script}.py", "--help"],
        cwd=ROOT,
        env=clean,
        capture_output=True,
        text=True,
        check=False,
    )
    assert found.returncode == 0, found.stderr
    assert "--model" in found.stdout

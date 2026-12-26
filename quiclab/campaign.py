"""Start runs and keep only sound recordings. The one way for every experiment: pilot, K8, Hayes, FlowBot."""
from __future__ import annotations

import itertools
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from . import recording
from .runtime import remove_partial_run

ROOT = Path(__file__).resolve().parents[1]
ATTEMPTS = 2           # a faulty recording is made once more


def run_once(runs_dir: Path, name: str, topology: Path, scenario: Path) -> bool:
    """Record one run in <runs_dir>/<name>, with the packet logs the checks need. An unfinished one is replaced."""
    remove_partial_run(Path(runs_dir) / name)
    status = subprocess.run([sys.executable, "-m", "quiclab", "--runs-dir", str(runs_dir), "run", "-c", str(topology),
                             "-s", str(scenario), "--run-id", name], cwd=ROOT, env={**os.environ, "QUICLAB_GTQ_LOGGING": "1"})
    return status.returncode == 0


def record(attempt: Callable[[], bool], run_dir: Path, expect=()) -> list[str]:
    """Call `attempt` until the recording in run_dir is sound, ATTEMPTS times at most; return the fault of each attempt
    ("" = sound). A faulty recording moves to <campaign>-failed_runs, so the campaign folder holds sound ones only and a
    later resume records the run again. Nothing is deleted. Warnings are printed and change nothing.
    expect: as in recording.warnings"""
    faults = []
    for _ in range(ATTEMPTS):
        if not attempt():
            faults.append("the run did not finish")
            continue
        faults.append(recording.fault(run_dir))
        if not faults[-1]:
            for w in recording.warnings(run_dir, expect):
                print(f"   look at: {w}", flush=True)
            break
        bad = run_dir.parent.with_name(f"{run_dir.parent.name}-failed_runs")
        bad.mkdir(exist_ok=True)
        dst = next(d for i in itertools.count(1) if not (d := bad / f"{run_dir.name}__bad{i}").exists())
        run_dir.rename(dst)
        print(f"!! {run_dir.name}: BAD RECORDING: {faults[-1]} -> {dst}", flush=True)
    return faults

#!/usr/bin/env python3
"""Run an offline batch (build, simulation, analysis) without disturbing a testbed run.

    .venv/bin/python simulation/batch_guard.py --what TEXT --cores N -- <command ...>
    .venv/bin/python simulation/batch_guard.py busy        # prints the testbed run in progress; exit code 1 if there is one

- While a testbed run is in progress the batch is paused (SIGSTOP) and goes on when the run has ended (user, 2026-11-20).
- All guards together use at most all cores but 2 (user, 2026-11-21): a batch waits until its cores are free. The claims
  are in .batch-slot, one line per guard; a claim of a dead guard is dropped.
Only the batch the guard started is ever signalled.
"""
from __future__ import annotations

import argparse
import fcntl
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SLOT = ROOT / ".batch-slot"
MAX_CORES = (os.cpu_count() or 4) - 2
POLL_S = 5


def testbed_run() -> str:
    """The testbed run in progress ("" if none): a process `python -m quiclab ... run ...` on this host"""
    for f in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            argv = f.read_bytes().decode(errors="replace").split("\0")
        except OSError:
            continue
        if any(argv[i:i + 2] == ["-m", "quiclab"] and "run" in argv[i + 2:] for i in range(len(argv))):
            return argv[argv.index("--run-id") + 1] if "--run-id" in argv else "unnamed run"
    return ""


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def claims(edit) -> bool:
    """edit([(pid, line)]) -> (new list, result), with the slot file locked"""
    SLOT.touch(exist_ok=True)
    with SLOT.open("r+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        old = [(int(m[1]), line) for line in fh.read().splitlines() if (m := re.search(r"pid=(\d+)", line))]
        new, result = edit([(p, line) for p, line in old if _alive(p)])
        fh.seek(0)
        fh.truncate()
        fh.write("".join(line + "\n" for _, line in new))
        return result


def claim(cores: int, what: str) -> bool:
    def edit(lines):
        used = sum(int(re.search(r"cores=(\d+)", line)[1]) for _, line in lines)
        if used + cores > MAX_CORES:
            return lines, False
        return [*lines, (os.getpid(), f"pid={os.getpid()} cores={cores} start={time.strftime('%F %T')} what={what}")], True
    return claims(edit)


def release() -> None:
    claims(lambda lines: ([x for x in lines if x[0] != os.getpid()], True))


def guard(cmd: list[str], cores: int, what: str) -> int:
    if cores > MAX_CORES:
        sys.exit(f"{cores} cores asked, at most {MAX_CORES} are allowed")
    while not claim(cores, what):
        print(f"{time.strftime('%T')} waiting for cores ({SLOT})", file=sys.stderr, flush=True)
        time.sleep(30)
    batch, paused = None, False

    def signal_batch(sig) -> None:
        try:
            os.killpg(batch.pid, sig)
        except ProcessLookupError:
            pass

    def stop(signum, frame):
        raise SystemExit(1)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        while run := testbed_run():
            print(f"{time.strftime('%T')} waiting for the testbed run {run}", file=sys.stderr, flush=True)
            time.sleep(POLL_S)
        batch = subprocess.Popen(cmd, start_new_session=True)
        while batch.poll() is None:
            run = testbed_run()
            if bool(run) != paused:
                paused = bool(run)
                signal_batch(signal.SIGSTOP if paused else signal.SIGCONT)
                print(f"{time.strftime('%T')} {'paused, testbed run ' + run if paused else 'running'}", file=sys.stderr, flush=True)
            try:
                batch.wait(POLL_S)
            except subprocess.TimeoutExpired:
                pass
        return batch.returncode
    finally:
        if batch and batch.poll() is None:
            signal_batch(signal.SIGCONT)
            signal_batch(signal.SIGTERM)
        release()


def main(argv: list[str]) -> int:
    if argv == ["busy"]:
        run = testbed_run()
        print(run or "none")
        return 1 if run else 0
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--what", required=True)
    ap.add_argument("--cores", type=int, default=1)
    ap.add_argument("command", nargs=argparse.REMAINDER, help="-- <command ...>")
    a = ap.parse_args(argv)
    cmd = a.command[1:] if a.command[:1] == ["--"] else a.command
    if not cmd:
        ap.error("no command")
    return guard(cmd, a.cores, a.what)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

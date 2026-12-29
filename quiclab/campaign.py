"""Start runs and keep only sound recordings. The one way for every experiment; experiments/run.py is its command line.

A campaign folder holds
  <run>/          one sound recording each
  _gen/           the plan of every run: <run>-topology.yaml, <run>.yaml (scenario), <run>-plan.json
  status.json     what the campaign is doing (written after every step)
  campaign.log    what happened, with times
  STOP            put there by `run.py stop`: no new run starts
  _part/          the simulation that is on now; it moves out when it has ended
Bad recordings are in <campaign>-failed_runs.
"""
from __future__ import annotations

import fcntl
import itertools
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import ram_files, recording, router_trace
from .config.scenario import load_scenario
from .config.schema import load_topology
from .runtime import code_version, remove_partial_run, run_finished, validate_run_id

ROOT = Path(__file__).resolve().parents[1]
ATTEMPTS = 2           # a faulty recording is made once more
BAD_IN_A_ROW = 3       # then something is wrong with the host
DISK_WARN_GB, DISK_STOP_GB = 50, 20
MEMORY_WAIT_S = 1800
EXTRA_S = 35           # a run takes this much longer than its scenario: container, set-up, checks [pilots]
SIM_S_PER_CLIENT = 3   # a simulated client costs this much time in a run of 180 s [100 clients: 2.2; 1000, from 10 s: about 4]
LOCK = ROOT / ".runs" / ".campaign-lock"      # one campaign at a time on this host


class CampaignError(Exception):
    pass


@dataclass(frozen=True)
class Plan:
    """One run. expect: the planned events ({event, what, start_s, end_s, expect: clients that should be congested}).
    files: {name: text} put beside the recording, for example who shares which link.
    simulator: options of simulation/quic/qrun.py when the run is simulated; None: it runs on the testbed.
    disturb: called with the container's name during the first recording only, to break it on purpose (experiments/audit.py)"""
    name: str
    topology: dict
    scenario: dict
    expect: list[dict] = field(default_factory=list)
    info: dict = field(default_factory=dict)
    files: dict[str, str] = field(default_factory=dict)
    disturb: Callable[[str], None] | None = None
    simulator: tuple[str, ...] | None = None


def run_once(runs_dir: Path, name: str, topology: Path, scenario: Path) -> bool:
    """Record one run in <runs_dir>/<name>, with the packet logs the checks need. An unfinished one is replaced."""
    remove_partial_run(Path(runs_dir) / name)
    status = subprocess.run([sys.executable, "-m", "quiclab", "--runs-dir", str(runs_dir), "run", "-c", str(topology),
                             "-s", str(scenario), "--run-id", name], cwd=ROOT, env={**os.environ, "QUICLAB_GTQ_LOGGING": "1"})
    return status.returncode == 0


def simulate_once(runs_dir: Path, name: str, topology: Path, scenario: Path, seed: int, options: tuple[str, ...] = (), children: set | None = None) -> bool:
    """The same with the simulator, on one core; it waits while the testbed runs (simulation/batch_guard.py). A simulated run has its
    `end` event from the beginning, so it is made in _part/ and moves out only when it is complete.
    children: holds the process while it is on, for the one who has to end it from another thread"""
    from evaluation.truth import congestion
    plan, part, run = (Path(runs_dir) / x / name for x in ("_gen", "_part", ""))
    for old in (part, run):
        remove_partial_run(old)
    plan.mkdir(parents=True, exist_ok=True)
    part.parent.mkdir(exist_ok=True)
    shutil.copyfile(topology, plan / "topology.yaml")
    shutil.copyfile(scenario, plan / "scenario.yaml")
    child = subprocess.Popen([sys.executable, "simulation/batch_guard.py", "--what", name, "--cores", "1", "--", sys.executable,
                              "simulation/quic/qrun.py", str(plan), str(part), "--seed", str(seed), *options], cwd=ROOT)
    children = set() if children is None else children
    children.add(child)
    try:
        if child.wait():
            return False
    except BaseException:
        child.terminate()                # the guard ends the simulation with it
        child.wait()
        raise
    finally:
        children.discard(child)
    (part / "code.json").write_text(json.dumps(code_version(), indent=1))
    congestion.write(part)
    part.rename(run)
    return True


def record(attempt: Callable[[], bool], run_dir: Path, expect=(), say: Callable[[str], None] = lambda x: print(x, flush=True)) -> list[str]:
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
                say(f"   look at: {w}")
            break
        bad = run_dir.parent.with_name(f"{run_dir.parent.name}-failed_runs")
        bad.mkdir(exist_ok=True)
        dst = next(d for i in itertools.count(1) if not (d := bad / f"{run_dir.name}__bad{i}").exists())
        run_dir.rename(dst)
        say(f"!! {run_dir.name}: BAD RECORDING: {faults[-1]} -> {dst}")
    return faults


def write_plan(folder: Path, plan: Plan) -> tuple[Path, Path]:
    """Write and check a plan; return its topology and scenario file. A plan that is already there must be the same one."""
    validate_run_id(plan.name)
    folder.mkdir(parents=True, exist_ok=True)
    topology, scenario = folder / f"{plan.name}-topology.yaml", folder / f"{plan.name}.yaml"
    for path, text in ((topology, yaml.safe_dump(plan.topology, sort_keys=False)), (scenario, yaml.safe_dump(plan.scenario, sort_keys=False)),
                       (folder / f"{plan.name}-plan.json", json.dumps({"run": plan.info, "events": plan.expect}, indent=1) + "\n")):
        if path.exists() and path.read_text() != text:
            raise CampaignError(f"{path} is another plan than the one to run now. Its recordings would not be comparable: use a new campaign folder.")
        path.write_text(text)
    load_scenario(scenario, load_topology(topology))
    return topology, scenario


def read_status(campaign: Path) -> dict:
    try:
        return json.loads((Path(campaign) / "status.json").read_text())
    except (OSError, ValueError):
        return {}


def running(lock: Path | None = None) -> str:
    """The campaign that is running on this host, "" if none. The lock dies with its process."""
    try:
        with (lock or LOCK).open("r+") as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return fh.read().strip() or "unknown"
    except FileNotFoundError:
        pass
    return ""


class Campaign:
    """Runs plans one after another in `folder`. Finished runs are kept, so the same command goes on after a stop.
    parallel: so many simulations at once. They have their own clock, so a busy host makes them slower and changes nothing else.
    The testbed runs in real time: there it is always one"""

    def __init__(self, folder: Path, plans: list[Plan], suite: str = "", parallel: int = 1):
        self.folder, self.plans, self.parallel = Path(folder), plans, parallel
        if parallel < 1 or parallel > 1 and any(p.simulator is None for p in plans):
            raise CampaignError("only simulations can run at the same time, the testbed makes one run at a time")
        self.children: set = set()                       # the simulations that are on, when there are several
        self.ending = threading.Event()
        self.disturbed: set[str] = set()
        names = [p.name for p in plans]
        if twice := sorted({n for n in names if names.count(n) > 1}):
            raise CampaignError(f"run names used twice: {', '.join(twice)}")
        self.status = {"suite": suite, "state": "starting", "pid": os.getpid(), "total": len(plans), "done": 0, "failed": {}, "current": "",
                       "started": time.strftime("%Y-%m-%d %H:%M:%S"), "code": code_version()["commit"]}

    def say(self, text: str) -> None:
        print(text, flush=True)
        with (self.folder / "campaign.log").open("a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {text}\n")

    def note(self, **changes) -> None:
        self.status |= changes | {"updated": time.strftime("%Y-%m-%d %H:%M:%S")}
        tmp = self.folder / "status.json.tmp"
        tmp.write_text(json.dumps(self.status, indent=1) + "\n")
        tmp.replace(self.folder / "status.json")

    def stop(self, why: str, code: int) -> int:
        self.say(f"STOP: {why}")
        self.note(state="stopped", why=why, current="", eta_s=None)
        return code

    def _enough_memory(self) -> bool:
        end = time.monotonic() + MEMORY_WAIT_S
        while (free := ram_files.available_gb()) < ram_files.MIN_AVAILABLE_GB:
            if time.monotonic() >= end:
                return False
            self.say(f"waiting: {free:.1f} GB memory available, a run needs {ram_files.MIN_AVAILABLE_GB} GB")
            time.sleep(60)
        return True

    def run(self, max_runs: int | None = None) -> int:
        """0: all sound; 1: some without a sound recording; 3: stopped by the user or max_runs; 4: disk; 5: memory;
        6: too many bad ones in a row"""
        self.folder.mkdir(parents=True, exist_ok=True)
        LOCK.parent.mkdir(exist_ok=True)
        with LOCK.open("a+") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                lock.seek(0)
                raise CampaignError(f"another campaign is running: {lock.read().strip()}") from None
            lock.truncate(0)
            lock.write(str(self.folder.resolve()))
            lock.flush()
            try:
                return self._run(max_runs)
            except KeyboardInterrupt:
                return self.stop("interrupted; the unfinished run is made again on resume", 3)
            except BaseException as e:
                self.note(state="crashed", why=repr(e), current="")
                raise

    def _run(self, max_runs: int | None) -> int:
        (self.folder / "STOP").unlink(missing_ok=True)
        files = {p.name: write_plan(self.folder / "_gen", p) for p in self.plans}         # a bad plan stops everything before the first run
        done = {p.name for p in self.plans if run_finished(self.folder / p.name)}
        todo = [p for p in self.plans if p.name not in done]
        self.say(f"{len(self.plans)} runs, {len(done)} already there, {len(todo)} to do, about {duration_text(planned_s(todo))}: {self.folder}")
        self.note(state="running", done=len(done))
        if self.parallel > 1:
            return self._several(todo, len(done), files, max_runs)
        failed: dict[str, str] = {}
        in_a_row = 0
        for i, plan in enumerate(todo):
            if why := self._not_now(i, max_runs):
                return self.stop(*why)
            self.say(f"== {len(done) + i + 1}/{len(self.plans)} {plan.name}")
            self.note(current=plan.name, current_since=time.time(), current_s=planned_s([plan]), eta_s=planned_s(todo[i:]))
            faults = self._recorded(plan, files[plan.name], self.say)
            for f in faults:
                in_a_row = in_a_row + 1 if f else 0
            if faults[-1]:
                failed[plan.name] = faults[-1]
            self.note(done=len(done) + i + 1 - len(failed), failed=failed, current="")
            if in_a_row >= BAD_IN_A_ROW:
                return self.stop(f"{in_a_row} bad recordings in a row, the last: {faults[-1]}. Find the cause on this host first", 6)
        return self._finished(failed)

    def _several(self, todo: list[Plan], before: int, files: dict, max_runs: int | None) -> int:
        """The same with `parallel` simulations at once. A stop lets those that are on finish"""
        failed: dict[str, str] = {}
        in_a_row = started = ended = 0
        why, on = None, {}                               # why it stops: (text, code)
        pool = ThreadPoolExecutor(self.parallel)
        try:
            while True:
                while why is None and started < len(todo) and len(on) < self.parallel:
                    if why := self._not_now(started, max_runs):
                        break
                    plan, started = todo[started], started + 1
                    self.say(f"== {before + started}/{len(self.plans)} {plan.name}")
                    on[pool.submit(self._recorded, plan, files[plan.name], lambda text, name=plan.name: self.say(f"{name}: {text.strip()}"))] = plan
                if not on:
                    break
                now = list(on.values())
                self.note(current=", ".join(p.name for p in now), current_since=time.time(), current_s=max(planned_s([p]) for p in now),
                          eta_s=planned_s(now + todo[started:]) / self.parallel)
                for job in wait(on, return_when=FIRST_COMPLETED).done:
                    plan, faults = on.pop(job), job.result()
                    ended += 1
                    for f in faults:
                        in_a_row = in_a_row + 1 if f else 0
                    if faults[-1]:
                        failed[plan.name] = faults[-1]
                    self.note(done=before + ended - len(failed), failed=failed)
                    if in_a_row >= BAD_IN_A_ROW and why is None:
                        why = f"{in_a_row} bad recordings in a row, the last: {faults[-1]}. Find the cause on this host first", 6
        except BaseException:                            # Ctrl-C reaches this thread only: end the simulations, and no second attempt
            self.ending.set()
            for child in list(self.children):
                child.terminate()
            raise
        finally:
            pool.shutdown(cancel_futures=True)
        return self.stop(*why) if why else self._finished(failed)

    def _not_now(self, started: int, max_runs: int | None) -> tuple[str, int] | None:
        """Why no further run may start: (text, exit code)"""
        if (self.folder / "STOP").exists():
            return "asked to stop; the same start command goes on", 3
        if max_runs is not None and started >= max_runs:
            return f"{max_runs} runs made as asked; the same start command goes on", 3
        free = shutil.disk_usage(self.folder).free / 1e9
        if free < DISK_STOP_GB:
            return f"{free:.0f} GB disk space free, less than {DISK_STOP_GB} GB. Nothing was deleted", 4
        if free < DISK_WARN_GB:
            self.say(f"WARNING: {free:.0f} GB disk space free")
        if not self._enough_memory():
            return "not enough memory. Stop other work", 5
        return None

    def _recorded(self, plan: Plan, files: tuple[Path, Path], say: Callable[[str], None]) -> list[str]:
        """Make one run; the fault of each attempt, "" = sound"""
        t0 = time.monotonic()
        faults = record(lambda: self._attempt(plan, *files), self.folder / plan.name, [(e["start_s"], e["end_s"], e["expect"]) for e in plan.expect], say)
        if not faults[-1]:                               # traces arrive as CSV: the container has no pyarrow
            for error in router_trace.compact_traces(self.folder / plan.name)["errors"]:
                say(f"   trace kept as CSV: {error}")
        say(f"   {faults[-1] or 'sound'} ({time.monotonic() - t0:.0f} s)")
        return faults

    def _finished(self, failed: dict[str, str]) -> int:
        self.say(f"FINISHED: {len(self.plans) - len(failed)} of {len(self.plans)} runs are sound"
                 + (f"; not: {', '.join(failed)}. The same start command tries them again" if failed else ""))
        self.note(state="finished", why="", current="", eta_s=None)
        return 1 if failed else 0

    def _attempt(self, plan: Plan, topology: Path, scenario: Path) -> bool:
        if self.ending.is_set():
            raise KeyboardInterrupt
        if plan.disturb and plan.name not in self.disturbed:
            self.disturbed.add(plan.name)
            threading.Thread(target=plan.disturb, args=(f"quiclab-{plan.name}",), daemon=True).start()
        ok = (run_once(self.folder, plan.name, topology, scenario) if plan.simulator is None else
              simulate_once(self.folder, plan.name, topology, scenario, plan.info["seed"], plan.simulator, self.children))
        if ok:
            for name, text in plan.files.items():
                (self.folder / plan.name / name).write_text(text)
        return ok


def planned_s(plans: list[Plan]) -> float:
    return sum(float(p.scenario["duration_s"]) + EXTRA_S if p.simulator is None else
               EXTRA_S + SIM_S_PER_CLIENT * len(p.topology["subscribers"]) * p.scenario["duration_s"] / 180 for p in plans)


def duration_text(seconds: float) -> str:
    minutes = round(seconds / 60)
    return f"{minutes} min" if minutes < 90 else f"{minutes // 60} h {minutes % 60:02d} min"

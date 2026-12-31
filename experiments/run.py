#!/usr/bin/env python3
"""Run experiments, on the testbed or in the simulator. The one command for every campaign.

    .venv/bin/python experiments/run.py list                          # the suites, and the campaigns on disk
    .venv/bin/python experiments/run.py plan pilot                    # check the plans and show them; runs nothing
    .venv/bin/python experiments/run.py start pilot --background      # goes on after the terminal is closed
    .venv/bin/python experiments/run.py start pilot --only p1,p2 --repeat 3
    .venv/bin/python experiments/run.py start pilot --campaign .runs/<folder>       # go on with a stopped campaign
    .venv/bin/python experiments/run.py status [--watch]
    .venv/bin/python experiments/run.py stop                          # after the run that is on now; --now: at once

A suite is a file with `plans(seed) -> list[Plan]` (quiclab/campaign.py): it says which runs there are, nothing else. Add it
to SUITES. The runs are called <name>-r<seed> (0.5 is written 0p5); --repeat 3 makes all runs with seed 1, then all with 2, then all with 3.
A suite of the simulator says so in its plans (Plan.simulator); its campaigns are in .sim-runs/, all others in .runs/.
--parallel 2 makes two simulations at once; the testbed always makes one run at a time.
At the end the campaign is evaluated (evaluation/campaign.py). --no-evaluate leaves that out, --without rmcat only the slowest
grouping method (half of the time with 1000 clients); evaluation/partial.py --fill adds it later. --truth-only writes only who was congested
when, why, on which link and with whom (<run>/truth/), without any detector or grouping method.
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from quiclab import campaign as Q  # noqa: E402
from quiclab.exceptions import QuiclabError  # noqa: E402
from quiclab.runtime import run_finished  # noqa: E402

# name -> (file, arguments of its plans(), what it is)
SUITES = {
    "pilot": ("experiments/pilot.py", {}, "the congestion ground truth: 9 runs, one tree, 6 controllers and queues"),
    "audit-quick": ("experiments/audit.py", {"quick": True}, "one run of each kind of the audit, about 20 minutes"),
    "audit": ("experiments/audit.py", {}, "runs with a known right answer, to check the whole pipeline; --repeat 3 for a night"),
    "hayes-2020": ("evaluation/baselines/hayes-2020/scenarios.py", {}, "the testbed cases of Hayes et al. 2020: 6 runs of 400 s"),
    "hayes-2020-smoke": ("evaluation/baselines/hayes-2020/scenarios.py", {"smoke": True}, "the same for 40 s, a wiring check"),
    "flowbot-2023": ("evaluation/baselines/flowbot-2023/mininet.py", {}, "the scenarios of FlowBot that fit the testbed"),
    "simulation": ("experiments/simulation.py", {}, "SIM1 to SIM6 in the simulator, 16 to 1000 clients; --repeat 10 for all 60 runs"),
    "emulation": ("experiments/emulation.py", {}, "the 26 scenarios on the testbed; --repeat 10 for all 170 runs. N4 is the plan of SIM1"),
    "emulation-fixed": ("experiments/emulation.py", {"test": "fixed"}, "8 of the 26 scenarios again without bitrate adaptation, same seeds"),
    "training": ("experiments/training.py", {}, "15 kinds of run to train a learned detector on; every seed draws other ones, --repeat 4 for 60 runs"),
    "training-sim": ("experiments/training.py", {"simulator": True}, "nine of these kinds in the simulator, other draws; --repeat 4 for 36 runs"),
    "robustness": ("experiments/robustness.py", {}, "five kinds of the training in eight versions: other fps and GOP, no adaptation, a bad way back; test only"),
    "emulation-wayback": ("experiments/wayback.py", {}, "four of the 26 scenarios again with a bad way back, same seeds; test only"),
    "simulation-hard": ("experiments/simulation_hard.py", {}, "SIM2h to SIM6h: harder events and clear time, bad way back; test only"),
    "abr": ("experiments/abr.py", {}, "the bitrate adaptation, 10 tests with 3 controllers in one run of 3 minutes; --repeat 3"),
    "abr-sim": ("experiments/abr.py", {"simulator": True}, "nine of the tests in the simulator, with BBR; about 10 s"),
    "copa": ("experiments/emulation.py", {"test": "copa"}, "Copa with and without copaUseRttStanding, with and without jitter: 4 runs of 80 s"),
}
RUNS, SIM_RUNS = ROOT / ".runs", ROOT / ".sim-runs"


def suite(name: str):
    """plans(seed) of a suite"""
    file, arguments, _ = SUITES[name]
    path = ROOT / file
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(f"suite_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return partial(module.plans, **arguments)


def select(name: str, repeat: int, first_seed: int, only: str | None) -> list[Q.Plan]:
    make, out = suite(name), []
    for seed in range(first_seed, first_seed + repeat):
        out += [replace(p, name=f"{p.name.replace('.', 'p')}-r{seed}", info={**p.info, "suite": name, "seed": seed}) for p in make(seed)]
    if only:
        parts, short = [x for x in only.split(",") if x], {p.name.split("-")[0] for p in out}

        def fits(p, x):
            return p.name.split("-")[0] == x if x in short else x in p.name            # S1 is not S10
        if unknown := [x for x in parts if not any(fits(p, x) for p in out)]:
            raise Q.CampaignError(f"no run of {name} has {', '.join(unknown)} in its name")
        out = [p for p in out if any(fits(p, x) for x in parts)]
    return out


def show(plans: list[Q.Plan]) -> None:
    for p in plans:
        cc = sorted({x["cc_algo"] for x in p.topology["publishers"].values()})
        print(f"  {p.name:44s} {'+'.join(cc):8s} {len(p.topology['subscribers']):3d} clients  {p.scenario['duration_s']:g} s")
    print(f"{len(plans)} runs, about {Q.duration_text(Q.planned_s(plans))}")


def campaigns() -> list[Path]:
    return sorted((d for root in (RUNS, SIM_RUNS) for d in root.glob("*") if (d / "status.json").exists()), key=lambda d: (d / "status.json").stat().st_mtime)


def the_campaign(given: Path | None) -> Path:
    """The one given, else the running one, else the last one"""
    if given:
        folder = given
    elif on := Q.running():
        folder = Path(on)
    elif known := campaigns():
        folder = known[-1]
    else:
        raise Q.CampaignError("no campaign yet")
    if not (folder / "status.json").exists():
        raise Q.CampaignError(f"{folder} is no campaign of run.py (no status.json)")
    return folder


def status_text(folder: Path) -> str:
    s = Q.read_status(folder)
    on = Q.running() == str(folder.resolve())
    state = s["state"] if on or s["state"] not in ("running", "starting") else "gone: its process has ended without a word; start it again to go on"
    lines = [f"{folder}", f"  {state}" + (f": {s['why']}" if s.get("why") else ""),
             f"  {s['done']} of {s['total']} runs sound" + (f", {len(s['failed'])} not" if s["failed"] else "")]
    if on and s["current"]:
        spent = time.time() - s["current_since"]
        lines += [f"  now: {s['current']}, {spent:.0f} s of about {s['current_s']:.0f} s",
                  f"  about {Q.duration_text(max(s['eta_s'] - spent, 0))} to go"]
    lines += [f"  not sound: {name}: {why}" for name, why in s["failed"].items()]
    return "\n".join(lines)


def write_truth(runs: list[Path], jobs: int) -> bool:
    """The ground truth of these runs, without the evaluation; False if one failed"""
    from evaluation.campaign import fitting_jobs, free_memory_gb

    def one(run: Path) -> bool:
        for part in ("cause", "groups"):                 # the labels are there since the recording; cause and groups need them
            if subprocess.run([sys.executable, "-W", "ignore", "-m", f"evaluation.truth.{part}", str(run)], cwd=ROOT, stdout=subprocess.DEVNULL).returncode:
                print(f"{run.name}: no ground truth, evaluation.truth.{part} failed", flush=True)
                return False
        print(f"{run.name}: ground truth written", flush=True)
        return True
    if not runs:
        return True
    with ThreadPoolExecutor(fitting_jobs(runs, jobs, free_memory_gb())) as pool:
        return all(list(pool.map(one, runs)))


def start(a) -> int:
    plans = select(a.suite, a.repeat, a.seed, a.only)
    home = RUNS if plans[0].simulator is None else SIM_RUNS
    folder = (a.campaign or home / f"{time.strftime('%Y-%m-%d_%H%M')}_{a.suite}").resolve()
    old = Q.read_status(folder).get("suite")
    if old and old != a.suite:
        raise Q.CampaignError(f"{folder} belongs to the suite {old}")
    if on := Q.running():
        raise Q.CampaignError(f"another campaign is running: {on}")
    if a.parallel < 1 or a.parallel > 1 and home == RUNS:
        raise Q.CampaignError("--parallel is for the simulator only, and at least 1")
    if a.background:
        folder.mkdir(parents=True, exist_ok=True)
        argv = [sys.executable, str(Path(__file__).resolve()), "start", a.suite, "--campaign", str(folder), "--repeat", str(a.repeat), "--seed", str(a.seed)]
        argv += ["--only", a.only] if a.only else []
        argv += ["--max-runs", str(a.max_runs)] if a.max_runs is not None else []
        argv += ["--parallel", str(a.parallel)] if a.parallel > 1 else []
        argv += ["--no-evaluate"] if a.no_evaluate else []
        argv += ["--without", a.without] if a.without else []
        argv += ["--truth-only"] if a.truth_only else []
        with (folder / "output.log").open("a") as out:
            child = subprocess.Popen(argv, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True)
        for _ in range(1200):                            # it checks all plans first, which takes some seconds
            time.sleep(0.1)
            if child.poll() is not None or (Q.running() and (folder / "status.json").exists()):
                break
        if child.poll() not in (None, 0, 3):
            print((folder / "output.log").read_text()[-2000:])
            raise Q.CampaignError(f"it did not start; see {folder / 'output.log'}")
        show(plans)
        print(f"started in the background: {folder}\n  .venv/bin/python experiments/run.py status --watch\n  .venv/bin/python experiments/run.py stop")
        return 0
    code = Q.Campaign(folder, plans, a.suite, a.parallel).run(a.max_runs)
    if home == SIM_RUNS and (runs := [str(d) for d in sorted(folder.iterdir()) if (d / "topology.yaml").exists() and run_finished(d)]):
        # every report on simulator runs has this table (user, 2026-11-20): a lost client is reported, it is no fault
        subprocess.run([sys.executable, "simulation/simlab/disconnects.py", *runs, "--md", str(folder / "disconnects.md")], cwd=ROOT)
    if code in (0, 1) and a.truth_only:
        print("writing the ground truth", flush=True)
        if not write_truth([folder / p.name for p in plans if run_finished(folder / p.name)], a.parallel):
            print("the ground truth is not complete; the recordings are not affected", flush=True)
            return 1
    elif code in (0, 1) and not a.no_evaluate:
        print("evaluating the campaign", flush=True)
        if subprocess.run([sys.executable, "-m", *(["evaluation.partial", str(folder), "--without", a.without] if a.without else ["evaluation.campaign", str(folder)])],
                          cwd=ROOT).returncode:
            print("the evaluation failed; the recordings are not affected", flush=True)
    return code


def stop(a) -> int:
    on = Q.running()
    if not on:
        print("no campaign is running")
        return 1
    folder = Path(on)
    (folder / "STOP").touch()
    if a.now:
        s = Q.read_status(folder)
        container = f"quiclab-{s['current']}"
        os.kill(s["pid"], signal.SIGINT)                            # the campaign first, so that it does not start the run again
        subprocess.run(["docker", "kill", "--signal", "INT", container], capture_output=True)
        for _ in range(60):                                         # it takes its network down first
            if not subprocess.run(["docker", "ps", "-q", "--filter", f"name=^{container}$"], capture_output=True, text=True).stdout.strip():
                break
            time.sleep(1)
        else:
            print(f"the container {container} is still there after 60 s")
        print(f"{folder}: stopping now; the run that is on is lost")
    else:
        print(f"{folder}: stops after the run that is on now")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="action", required=True)
    sub.add_parser("list", help="the suites and the campaigns on disk")
    for name, what in (("plan", "check and show the plans, run nothing"), ("start", "start a campaign or go on with it")):
        p = sub.add_parser(name, help=what)
        p.add_argument("suite", choices=SUITES)
        p.add_argument("--only", help="names of scenarios (S1) or parts of run names, with commas")
        p.add_argument("--repeat", type=int, default=1, help="how many seeds")
        p.add_argument("--seed", type=int, default=1, help="the first seed")
        if name == "start":
            p.add_argument("--campaign", type=Path, help="folder; default .runs/<date>_<suite> (.sim-runs/ for the simulator)")
            p.add_argument("--max-runs", type=int, help="stop after this many")
            p.add_argument("--background", action="store_true")
            p.add_argument("--parallel", type=int, default=1, help="so many simulations at once; not for the testbed")
            after = p.add_mutually_exclusive_group()
            after.add_argument("--no-evaluate", action="store_true", help="only record")
            after.add_argument("--truth-only", action="store_true", help="record and write the ground truth; no detector, no grouping method")
            after.add_argument("--without", choices=("rmcat",), help="evaluate without this grouping method; it can be added later")
    p = sub.add_parser("status", help="what a campaign is doing")
    p.add_argument("campaign", nargs="?", type=Path)
    p.add_argument("--watch", action="store_true", help="again every 5 s until it ends")
    p = sub.add_parser("stop", help="stop the running campaign after its current run")
    p.add_argument("--now", action="store_true", help="give up the current run")
    a = ap.parse_args(argv)
    if a.action in ("plan", "start") and (a.repeat < 1 or a.seed < 1):
        ap.error("--repeat and --seed start at 1")
    try:
        if a.action == "list":
            for name, (_, _, what) in SUITES.items():
                print(f"  {name:18s} {what}")
            for d in campaigns():
                s = Q.read_status(d)
                print(f"  {d.name}: {s['state']}, {s['done']} of {s['total']} sound")
            return 0
        if a.action == "plan":
            plans = select(a.suite, a.repeat, a.seed, a.only)
            with tempfile.TemporaryDirectory() as tmp:
                for plan in plans:
                    Q.write_plan(Path(tmp), plan)
            show(plans)
            return 0
        if a.action == "start":
            return start(a)
        if a.action == "stop":
            return stop(a)
        folder = the_campaign(a.campaign)
        print(status_text(folder))
        while a.watch and Q.running() == str(folder.resolve()):
            time.sleep(5)
            print("\n" + status_text(folder), flush=True)
        return 0
    except (Q.CampaignError, QuiclabError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())

"""The campaign runner (quiclab/campaign.py, experiments/run.py), with runs that only pretend."""
import json
import multiprocessing
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments"))
import run as runner  # noqa: E402

from quiclab import campaign as Q  # noqa: E402


def plan(name, seconds=10):
    topology = {"publishers": {"pub": {"cc_algo": "bbr2", "ladder_kbps": [1000]}}, "subscribers": {"a": {"connects_to": "pub", "rate_kbps": 1000}},
                "links": [{"from": "pub", "to": "a"}]}
    return Q.Plan(name, topology, {"duration_s": seconds}, files={"who.txt": name})


@pytest.fixture
def pretend(tmp_path, monkeypatch):
    """script: what each attempt does, in order: ok, bad (a fault), crash (does not finish), or a function"""
    state = SimpleNamespace(script=[], calls=[], faults={})
    monkeypatch.setattr(Q, "LOCK", tmp_path / "lock")

    def run_once(folder, name, topology, scenario):
        state.calls.append(name)
        what = state.script.pop(0) if state.script else "ok"
        if callable(what):
            what = what() or "ok"
        if what == "crash":
            return False
        d = folder / name
        d.mkdir()
        (d / "events.csv").write_text("event\nend,\n")
        (d / "fault").write_text("a pause" if what == "bad" else "")
        return True
    monkeypatch.setattr(Q, "run_once", run_once)
    monkeypatch.setattr(Q.recording, "fault", lambda d: (d / "fault").read_text())
    monkeypatch.setattr(Q.recording, "warnings", lambda d, expect=(): [])
    monkeypatch.setattr(Q.ram_files, "available_gb", lambda: 60.0)
    monkeypatch.setattr(Q.shutil, "disk_usage", lambda p: SimpleNamespace(free=500e9))
    return state


def test_all_runs_are_made_and_written_down(tmp_path, pretend):
    c = Q.Campaign(tmp_path / "c", [plan("x"), plan("y")], "s")
    assert c.run() == 0 and pretend.calls == ["x", "y"]
    s = Q.read_status(tmp_path / "c")
    assert (s["state"], s["done"], s["total"], s["failed"], s["current"]) == ("finished", 2, 2, {}, "")
    assert (tmp_path / "c" / "x" / "who.txt").read_text() == "x"
    assert "FINISHED: 2 of 2" in (tmp_path / "c" / "campaign.log").read_text()
    assert Q.running() == ""


def test_the_same_command_goes_on(tmp_path, pretend):
    plans = [plan("x"), plan("y"), plan("z")]
    assert Q.Campaign(tmp_path / "c", plans).run(max_runs=1) == 3
    assert Q.read_status(tmp_path / "c")["done"] == 1
    assert Q.Campaign(tmp_path / "c", plans).run() == 0 and pretend.calls == ["x", "y", "z"]
    assert Q.read_status(tmp_path / "c")["done"] == 3


def test_a_bad_recording_is_made_once_more_and_kept_aside(tmp_path, pretend):
    pretend.script = ["bad", "ok", "bad", "bad", "ok"]
    assert Q.Campaign(tmp_path / "c", [plan("x"), plan("y"), plan("z")]).run() == 1
    s = Q.read_status(tmp_path / "c")
    assert s["done"] == 2 and s["failed"] == {"y": "a pause"}
    assert sorted(d.name for d in (tmp_path / "c-failed_runs").iterdir()) == ["x__bad1", "y__bad1", "y__bad2"]
    assert Q.Campaign(tmp_path / "c", [plan("x"), plan("y"), plan("z")]).run() == 0 and pretend.calls[-1] == "y"


def test_a_run_is_disturbed_in_its_first_recording_only(tmp_path, pretend):
    import threading
    from dataclasses import replace
    seen, called = [], threading.Event()

    def disturb(container):
        seen.append(container)
        called.set()
    pretend.script = ["bad", "ok"]
    assert Q.Campaign(tmp_path / "c", [replace(plan("x"), disturb=disturb)]).run() == 0 and called.wait(5)
    assert seen == ["quiclab-x"] and pretend.calls == ["x", "x"]
    assert "disturb" not in (tmp_path / "c" / "_gen" / "x-plan.json").read_text()


def test_three_bad_ones_in_a_row_stop_it(tmp_path, pretend):
    pretend.script = ["bad", "ok", "crash", "bad", "bad", "bad"]
    assert Q.Campaign(tmp_path / "c", [plan(x) for x in "wxyz"]).run() == 6 and pretend.calls == ["w", "w", "x", "x", "y", "y"]
    assert "in a row" in Q.read_status(tmp_path / "c")["why"]


def test_stop_file_disk_and_memory(tmp_path, pretend, monkeypatch):
    folder = tmp_path / "c"
    pretend.script = [lambda: (folder / "STOP").touch()]
    assert Q.Campaign(folder, [plan("x"), plan("y")]).run() == 3 and pretend.calls == ["x"]
    assert Q.Campaign(folder, [plan("x"), plan("y")]).run() == 0                     # the old STOP does not count
    monkeypatch.setattr(Q.shutil, "disk_usage", lambda p: SimpleNamespace(free=10e9))
    assert Q.Campaign(tmp_path / "d", [plan("x")]).run() == 4
    monkeypatch.setattr(Q.shutil, "disk_usage", lambda p: SimpleNamespace(free=500e9))
    monkeypatch.setattr(Q, "MEMORY_WAIT_S", 0)
    monkeypatch.setattr(Q.ram_files, "available_gb", lambda: 1.0)
    assert Q.Campaign(tmp_path / "d", [plan("x")]).run() == 5 and len(pretend.calls) == 2


def test_ctrl_c_leaves_a_campaign_that_goes_on(tmp_path, pretend):
    def ctrl_c():
        raise KeyboardInterrupt
    pretend.script = ["ok", ctrl_c]
    assert Q.Campaign(tmp_path / "c", [plan("x"), plan("y")]).run() == 3
    assert Q.read_status(tmp_path / "c")["state"] == "stopped" and Q.running() == ""
    assert Q.Campaign(tmp_path / "c", [plan("x"), plan("y")]).run() == 0


def test_a_changed_plan_does_not_mix_with_the_old_recordings(tmp_path, pretend):
    Q.Campaign(tmp_path / "c", [plan("x")]).run()
    with pytest.raises(Q.CampaignError, match="another plan"):
        Q.Campaign(tmp_path / "c", [plan("x", 20)]).run()
    with pytest.raises(Q.CampaignError, match="twice"):
        Q.Campaign(tmp_path / "d", [plan("x"), plan("x")])


def _hold(path, ready, leave):
    import fcntl
    with open(path, "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write("/other/campaign")
        f.flush()
        ready.set()
        leave.wait(10)


def test_one_campaign_at_a_time(tmp_path, pretend):
    ready, leave = multiprocessing.Event(), multiprocessing.Event()
    p = multiprocessing.Process(target=_hold, args=(tmp_path / "lock", ready, leave))
    p.start()
    ready.wait(10)
    assert Q.running() == "/other/campaign"
    with pytest.raises(Q.CampaignError, match="/other/campaign"):
        Q.Campaign(tmp_path / "c", [plan("x")]).run()
    leave.set()
    p.join()
    assert Q.running() == "" and pretend.calls == []


def test_a_simulation_that_breaks_off_leaves_no_run(tmp_path, monkeypatch):
    """its `end` event is there from the beginning"""
    ends = []

    class Child:
        def __init__(self, argv, cwd):
            part = Path(argv[argv.index("simulation/quic/qrun.py") + 2])
            part.mkdir()
            (part / "events.csv").write_text("event\nend,\n")

        def wait(self):
            what = script.pop(0) if script else 0
            if what == "ctrl-c":
                raise KeyboardInterrupt
            return what

        def terminate(self):
            ends.append("stopped")
    monkeypatch.setattr(Q, "subprocess", SimpleNamespace(Popen=Child))
    monkeypatch.setattr(Q, "code_version", dict)
    from evaluation.truth import congestion
    monkeypatch.setattr(congestion, "write", lambda run: None)
    for x in ("t", "s"):
        (tmp_path / x).write_text(x)
    script, run = [1, "ctrl-c"], tmp_path / "c" / "x"
    args = (tmp_path / "c", "x", tmp_path / "t", tmp_path / "s", 1)
    assert not Q.simulate_once(*args) and not run.exists() and not ends
    with pytest.raises(KeyboardInterrupt):
        Q.simulate_once(*args)
    assert ends == ["stopped"] and not run.exists()
    assert Q.simulate_once(*args) and Q.run_finished(run) and (run / "code.json").exists()


@pytest.mark.parametrize("name", ["pilot", "hayes-2020", "hayes-2020-smoke"])
def test_the_plans_of_a_suite_are_valid(tmp_path, name):
    plans = runner.select(name, 2, 1, None)
    half = len(plans) // 2
    assert all(p.name.endswith("-r1") for p in plans[:half]) and all(p.name.endswith("-r2") for p in plans[half:])
    assert plans[0].scenario != plans[half].scenario                                  # another seed is another run
    for p in plans[:half]:
        Q.write_plan(tmp_path, p)
        assert json.loads((tmp_path / f"{p.name}-plan.json").read_text())["run"]["suite"] == name


def test_only_picks_runs_and_refuses_typos():
    assert [p.name for p in runner.select("pilot", 1, 3, "p1,p8")] == ["p1-bbr2-pfifo-r3", "p8-cubic-red-r3"]
    with pytest.raises(Q.CampaignError, match="p77"):
        runner.select("pilot", 1, 1, "p1,p77")


def test_the_short_name_of_a_scenario_means_that_one():
    assert [p.name for p in runner.select("emulation", 1, 1, "S1,N4")] == ["S1-evening-peering-peak-r1", "N4-planned-overload-pfifo-r1"]
    assert len(runner.select("emulation", 1, 1, "busy-region")) == 8


@pytest.fixture
def simulated(pretend, monkeypatch):
    """Simulations that only pretend; `most` is how many were on at once"""
    import threading
    import time
    lock, state = threading.Lock(), SimpleNamespace(on=0, most=0, wait=0.05)

    def simulate_once(folder, name, topology, scenario, seed, options, children):
        with lock:
            state.on += 1
            state.most = max(state.most, state.on)
        child = threading.Event()
        child.terminate = child.set
        children.add(child)
        ended = child.wait(state.wait)
        children.discard(child)
        with lock:
            state.on -= 1
            return not ended and Q.run_once(folder, name, topology, scenario)
    monkeypatch.setattr(Q, "simulate_once", simulate_once)
    state.time = time
    return state


def sims(names):
    from dataclasses import replace
    return [replace(plan(x), simulator=(), info={"seed": 1}) for x in names]


def test_simulations_run_two_at_a_time(tmp_path, pretend, simulated):
    assert Q.Campaign(tmp_path / "c", sims("uvwxyz"), parallel=2).run() == 0
    s = Q.read_status(tmp_path / "c")
    assert simulated.most == 2 and sorted(pretend.calls) == list("uvwxyz")
    assert (s["state"], s["done"], s["failed"], s["current"]) == ("finished", 6, {}, "")
    assert "x: sound" in (tmp_path / "c" / "campaign.log").read_text()
    assert Q.Campaign(tmp_path / "c", sims("uvwxyz"), parallel=2).run() == 0 and len(pretend.calls) == 6


def test_the_testbed_never_makes_two_runs_at_once(tmp_path, pretend):
    with pytest.raises(Q.CampaignError, match="one run at a time"):
        Q.Campaign(tmp_path / "c", [*sims("x"), plan("y")], parallel=2)
    assert runner.main(["start", "pilot", "--parallel", "2", "--campaign", str(tmp_path / "d")]) == 2 and not (tmp_path / "d").exists()


def test_a_stop_and_bad_runs_with_two_at_a_time(tmp_path, pretend, simulated):
    folder = tmp_path / "c"
    pretend.script = [lambda: (folder / "STOP").touch()]
    assert Q.Campaign(folder, sims("wxyz"), parallel=2).run() == 3
    assert Q.read_status(folder)["done"] == 2 and Q.read_status(folder)["current"] == ""           # those that were on are kept
    pretend.script = ["bad"] * 20
    assert Q.Campaign(tmp_path / "d", sims("uvwxyz"), parallel=2).run() == 6
    pretend.script = []
    assert Q.Campaign(tmp_path / "e", sims("uvwxyz"), parallel=2).run(max_runs=3) == 3 and Q.read_status(tmp_path / "e")["done"] == 3


def test_ctrl_c_ends_both_simulations_and_starts_none_again(tmp_path, pretend, simulated, monkeypatch):
    simulated.wait, begun = 20, simulated.time.monotonic()

    def ctrl_c(*args, **more):
        while simulated.on < 2:
            simulated.time.sleep(0.01)
        raise KeyboardInterrupt
    monkeypatch.setattr(Q, "wait", ctrl_c)
    assert Q.Campaign(tmp_path / "c", sims("wxyz"), parallel=2).run() == 3
    assert simulated.time.monotonic() - begun < 10 and simulated.on == 0 and pretend.calls == []
    assert Q.read_status(tmp_path / "c")["state"] == "stopped" and Q.running() == ""


@pytest.mark.parametrize("more, module", [([], ["evaluation.campaign"]), (["--no-evaluate"], None), (["--truth-only"], ["evaluation.truth.cause", "evaluation.truth.groups"]), (["--without", "rmcat"], ["evaluation.partial", "--without", "rmcat"])])
def test_what_comes_after_the_recordings(tmp_path, pretend, simulated, monkeypatch, more, module):
    called = []
    monkeypatch.setattr(Q, "code_version", lambda: {"commit": ""})
    monkeypatch.setattr(runner, "SIM_RUNS", tmp_path)
    monkeypatch.setattr(runner, "select", lambda *a: sims("xy"))
    monkeypatch.setattr(runner.subprocess, "run", lambda argv, **kw: called.append(argv[1:]) or SimpleNamespace(returncode=0))
    monkeypatch.setattr("evaluation.campaign.fitting_jobs", lambda runs, jobs, free: jobs)
    folder = tmp_path / "c"
    assert runner.main(["start", "simulation", "--parallel", "2", "--campaign", str(folder), *more]) == 0
    if more == ["--truth-only"]:                         # both, for each of the two runs
        assert sorted((c[3], Path(c[4]).name) for c in called if "-m" in c) == [(m, r) for m in module for r in ("x", "y")]
    else:
        assert [[x for x in c if x not in ("-m", str(folder))] for c in called if c[0] == "-m"] == ([module] if module else [])

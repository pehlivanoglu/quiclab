"""The campaign evaluation: which runs count, what is computed again, the intervals and the warnings to the reader."""
import json

import pytest

from evaluation import campaign as E


def test_interval_needs_enough_configurations_and_holds_the_mean():
    assert E.interval([0.5] * (E.MIN_CONFIGS - 1)) is None
    assert E.interval([0.5] * E.MIN_CONFIGS) == [0.5, 0.5]
    x = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]
    low, high = E.interval([*x, "", None])                       # no value: left out, not counted as 0
    assert 0.25 < low < 0.45 < high < 0.65


def test_repeats_of_a_configuration_are_one_value():
    rows = [{"run_id": f"a-r{i}", "config": "a"} for i in (1, 2)] + [{"run_id": "b-r1", "config": "b"}]
    details = [{"run_id": "a-r2"}, {"run_id": "b-r1"}]
    parts = E.by_config(rows, details)
    assert [(len(r), [d["run_id"] for d in x]) for r, x in parts] == [(2, ["a-r2"]), (1, ["b-r1"])]


def test_plain_makes_json_numbers():
    import numpy as np
    assert E.plain({"a": np.float64(1.23456789), "b": [np.nan, np.int64(3), ""], 4: None}) == {"a": 1.234568, "b": [None, 3, ""], "4": None}


@pytest.fixture
def camp(tmp_path, monkeypatch):
    """Three pretend runs: two sound ones and a faulty one"""
    for n in ("a-r1", "a-r2", "bad-r1"):
        d = tmp_path / "camp" / n
        d.mkdir(parents=True)
        for f in ("topology.yaml", "scenario.yaml"):
            (d / f).write_text("x")
        (d / "events.csv").write_text("event\n")
    calls = tmp_path / "calls"
    calls.write_text("")

    def pretend(run):
        with calls.open("a") as f:
            f.write(run.name + "\n")
        bad = run.name.startswith("bad")
        base = {"run_id": run.name, "config": run.name[:-3], "cc": "bbr2", "queue": "pfifo"}
        health = {"run_id": run.name, "status": "faulty" if bad else "sound", "fault": "no frames" if bad else "", "warnings": [], "commit": "c", "changed_files": 0}
        if bad:
            return {"health": health, "about": base}
        det = base | dict.fromkeys(E.D.RUN[5:], 0) | {"start": "network", "congestions": 2, "found": 1, "congestions_all": 2, "found_all": 1, "congested_s": 4.0, "clear_s": 100.0, "watched_s": 104.0}
        ep = dict.fromkeys(E.D.EPISODE, 0) | {"run_id": run.name, "client_id": "a1", "start": "network", "found": 1, "delay_s": 0.2, "congested_s": 2.0} | {f"level_{d}": "mild" for d in (600, 400, 300)}
        score = {"detector": [det], "episodes": [ep, ep], "false_alarms": [], "false_alarm_run": dict.fromkeys(E.F.RUN, 0) | base}
        other = score | {"detector": [det | {"found": 2, "found_all": 2}]}
        return {"health": health, "about": base, "methods": {"hayes": "ValueError: x"}, **score, "other_detectors": {n: other for n in E.DETECTORS[1:]}, "grouping": [], "groups": [],
                "congestion": [{k: det.get(k, 1) for k in E.CONGESTION}], "events": []}
    monkeypatch.setattr(E, "evaluate_run", pretend)
    monkeypatch.setattr(E, "run_finished", lambda d: True)
    monkeypatch.setattr(E, "fitting_jobs", lambda runs, jobs, free: 2)
    return tmp_path / "camp", calls


def test_faulty_run_is_listed_and_left_out(camp):
    folder, _ = camp
    d = E.evaluate(folder, say=lambda x: None)
    assert [(h["run_id"], h["status"]) for h in d["health"]] == [("a-r1", "sound"), ("a-r2", "sound"), ("bad-r1", "faulty")]
    assert {r["run_id"] for r in d["detector_runs"]} == {"a-r1", "a-r2"}
    assert [(r["congestions"], r["found"], r["configs"]) for r in d["detector"] if r["group"] == "all"] == [(4, 0.5, 1)]
    assert [(r["level"], r["congestions"]) for r in d["harm"] if r["group"] == "all" and r["player_ms"] == 600] == [("mild", 4), ("serious", 0), ("harmful", 0)]
    other, = d["other_detectors"].values()                       # beside it, never mixed with it
    assert [(r["congestions"], r["found"]) for r in other["detector"] if r["group"] == "all"] == [(4, 1.0)]
    table = [x.split(",")[:3] for x in (folder / "evaluation" / "detector.csv").read_text().splitlines()]
    assert table[0][0] == "detector_name" and [x[0] for x in table[1:] if x[1] == "all"] == list(E.DETECTORS)
    text = " ".join(d["cautions"])
    assert "Only 1 different configurations" in text and "1 of 3 runs" in text and "hayes (a-r1)" in text
    assert json.loads((folder / "evaluation" / "results.json").read_text())["detector"][0]["found"] == 0.5
    assert (folder / "evaluation" / "health.csv").read_text().count("\n") == 4


def test_only_changed_runs_are_computed_again(camp):
    folder, calls = camp
    E.evaluate(folder, say=lambda x: None)
    E.evaluate(folder, say=lambda x: None)
    assert sorted(calls.read_text().split()) == ["a-r1", "a-r2", "bad-r1"]
    (folder / "a-r2" / "events.csv").write_text("event\nmore\n")    # made again
    E.evaluate(folder, say=lambda x: None)
    assert sorted(calls.read_text().split()) == ["a-r1", "a-r2", "a-r2", "bad-r1"]


def test_a_crash_is_reported_not_hidden(camp, monkeypatch):
    folder, _ = camp
    old = E.evaluate_run

    def crash(run):
        if run.name == "a-r2":
            raise RuntimeError("boom")
        return old(run)
    monkeypatch.setattr(E, "evaluate_run", crash)
    d = E.evaluate(folder, say=lambda x: None)
    assert {h["run_id"]: h["fault"] for h in d["health"]}["a-r2"] == "evaluation failed: RuntimeError: boom"


def test_large_runs_are_evaluated_one_by_one(tmp_path, monkeypatch):
    from types import SimpleNamespace
    size = {"small": (17, 180), "large": (1000, 180)}
    monkeypatch.setattr(E, "load_topology", lambda path: SimpleNamespace(subscribers=[0] * size[path.parent.name][0], s=size[path.parent.name][1]))
    monkeypatch.setattr(E, "load_scenario", lambda path, topo: SimpleNamespace(duration_s=topo.s))
    small, large = tmp_path / "small", tmp_path / "large"
    assert E.fitting_jobs([small] * 9, 4, 55) == 4
    assert E.fitting_jobs([large] * 9, 4, 55) == 2                   # 20 GB each
    assert E.fitting_jobs([small, large, small], 4, 27) == 3 and E.fitting_jobs([small, large, small], 4, 10) == 1


def test_no_finished_run(tmp_path):
    with pytest.raises(SystemExit):
        E.evaluate(tmp_path)


def test_an_older_recording_is_sound_only_without_another_fault(tmp_path, monkeypatch):
    (tmp_path / "topology.yaml").write_text("x")
    old = "r0-eth1: settings not recorded; the code version is not recorded"
    monkeypatch.setattr(E.recording, "fault", lambda run: old)
    assert E.fault_of(tmp_path) == ("", True)
    monkeypatch.setattr(E.recording, "fault", lambda run: old + "; client a1: no frames")
    assert E.fault_of(tmp_path) == ("client a1: no frames", True)
    (tmp_path / "code.json").write_text("{}")                    # a new recording must have everything
    assert E.fault_of(tmp_path)[0].startswith(old)

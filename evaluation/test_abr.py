"""The bitrate logs: the checks of every run (quiclab/abr_log.py), the measures (evaluation/abr.py) and the plans (experiments/abr.py)"""
import json
from types import SimpleNamespace

import pandas as pd
import pytest

from evaluation import abr as A
from experiments import abr as E
from quiclab import abr_log
from quiclab.config.scenario import load_scenario
from quiclab.config.schema import AbrConfig, load_topology
from quiclab.campaign import write_plan

SERVER = SimpleNamespace(gop_ms=1000, fps=30, ladder_kbps=[800, 2000, 5000], send_buffer_ms=500, abr=AbrConfig(mode="full"))
CLIENT = SimpleNamespace(rate_kbps=5000, start_kbps=None)
# boundary 1 after the first second: DOWN, clean x 4 with an UP at the fourth, then that UP fails
STEPS = [(1, "congested", "DOWN", 5000, 2000, 4, 0), (2, "clean", "STAY", 2000, 2000, 4, 0), (3, "clean", "STAY", 2000, 2000, 4, 0),
         (4, "clean", "STAY", 2000, 2000, 4, 0), (5, "clean", "UP", 2000, 5000, 4, 0), (6, "congested", "FAILED_UP", 5000, 2000, 3, 1),
         (7, "unclear", "STAY", 2000, 2000, 12, 0), (8, "clean", "STAY", 2000, 2000, 12, 0)]


def write(folder, sid="a", steps=STEPS, change=lambda f: f, zero=0):
    folder.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([(zero + b * 1_000_000, b, s, a, o, n, w, k) for b, s, a, o, n, w, k in steps],
                 columns=["t_us", "boundary", "state", "action", "old_kbps", "new_kbps", "wait_gops", "skip"]).to_csv(folder / f"{sid}-abr.csv", index=False)
    rate = [steps[0][3]] + [s[4] for s in steps]
    rows = []
    for i in range(30 * len(rate)):
        at = zero + round(i * 1e6 / 30)
        rows.append([i, i // 30, int(i % 30 == 0), rate[i // 30], rate[i // 30] * 1000 // 240, at, at + 1000, at + 60_000, None, None])
    f = pd.DataFrame(rows, columns=["index", "gop", "keyframe", "rate_kbps", "size", "ready_us", "first_sent_us", "acked_us", "dropped_us", "reason"])
    f = change(f)
    f.to_csv(folder / f"{sid}-abrframes.csv", index=False)
    return f


def test_a_run_that_follows_the_rule(tmp_path):
    write(tmp_path)
    assert abr_log.faults(tmp_path, "a", SERVER, CLIENT) == []


def at(row, column, value):
    def change(f):
        f.loc[row, column] = value
        return f
    return change


@pytest.mark.parametrize("change, text", [
    (at(40, "rate_kbps", 800), "changed inside a GOP, at frame 40"),
    (at(slice(0, 29), "rate_kbps", 2000), "first 2000; planned from 5000"),
    (at(slice(0, 200), "size", 5000), "its renditions make"),
    (at(50, "first_sent_us", 50 * 33_333 + 600_000), "frame 50 left after more than 500 ms"),
    (at(50, "dropped_us", 3_000_000), "without a reason"),
    (at(50, ["dropped_us", "reason"], [3_000_000, "expired"]), "skipped after a byte of it had left"),
    (at(50, ["dropped_us", "reason", "first_sent_us"], [50 * 33_333 + 400_000, "expired", None]), "as expired before it was 500 ms old"),
    (at(50, ["dropped_us", "reason"], [50 * 33_333 + 550_000, "lost"]), "as lost before it was 600 ms old"),
])
def test_frames_against_the_rule(tmp_path, change, text):
    write(tmp_path, change=change)
    assert any(text in x for x in abr_log.faults(tmp_path, "a", SERVER, CLIENT)), abr_log.faults(tmp_path, "a", SERVER, CLIENT)


def test_steps_against_the_rule(tmp_path):
    early = [s if s[0] != 3 else (3, "unclear", "STAY", 2000, 2000, 4, 0) for s in STEPS]
    write(tmp_path, steps=early)
    assert any("went up before 4 clean GOPs" in x for x in abr_log.faults(tmp_path, "a", SERVER, CLIENT))
    write(tmp_path, steps=[(1, "congested", "DOWN", 5000, 800, 3, 0), *((k, "clean", "STAY", 800, 800, 3, 0) for k in (2, 3)), (4, "clean", "UP", 800, 5000, 3, 0)])
    assert any("more than one step" in x for x in abr_log.faults(tmp_path, "a", SERVER, CLIENT))
    write(tmp_path)
    fixed = SimpleNamespace(**{**vars(SERVER), "abr": AbrConfig()})
    assert any("although it is fixed" in x for x in abr_log.faults(tmp_path, "a", fixed, CLIENT))


@pytest.fixture
def run(tmp_path):
    """9 s of one client; run time 0 is at 1000 s. Frame 45 comes 0.7 s late, frame 200 never"""
    d = tmp_path / "x-r1"
    zero = 1_000_000_000
    f = write(d / "publishers" / "pub", zero=zero)
    (d / "topology.yaml").write_text("publishers: {pub: {ladder_kbps: [800, 2000, 5000], cc_algo: cubic, abr: {mode: full}}}\n"
                                     "subscribers: {a: {connects_to: pub, rate_kbps: 5000}}\nlinks: [{from: pub, to: a}]\n")
    (d / "events.csv").write_text(f"event,at_s,applied_s,applied_unix_ns\nepoch,0,0,{zero * 1000}\nend,9,9,{(zero + 9_000_000) * 1000}\n")
    (d / "clients").mkdir()
    got = f[["index"]].assign(recv_us=f.ready_us + 50_000)
    got.loc[120, "recv_us"] += 700_000
    got.drop(index=200).to_csv(d / "clients" / "a-frames.csv", index=False)
    (d / "truth").mkdir()
    (d / "truth" / "congestion.csv").write_text("client_id,t_onset,t_end\na,0.5,1.2\na,5.4,6.0\n")
    return d


def test_measures(run):
    r, = A.client_rows(run)
    assert (r["cc"], r["mode"], r["verdict"]) == ("cubic", "full", "")
    assert r["seconds"] == pytest.approx(9 - 1 / 30 - 5, abs=1e-3) and r["late_share"] == pytest.approx(2 / 120)
    per_minute = 60 / r["seconds"]
    assert r["changes_min"] == pytest.approx(2 * per_minute) and r["failed_ups_min"] == r["skips_min"] == pytest.approx(per_minute)
    assert r["congestions_h"] == pytest.approx(2 * 60 * per_minute) and r["after_up_h"] == pytest.approx(60 * per_minute)


def test_after_up(run):
    e = [{"client_id": "a", "t_onset": t} for t in (4.9, 5.1, 7.9, 8.1)]
    assert A.after_up(run, e) == [False, True, True, False]
    (run / "publishers" / "pub" / "a-abr.csv").unlink()              # an older run
    assert A.after_up(run, e) == [False] * 4


def test_recovery(run):
    plan = run.parent / "_gen" / "x-r1-plan.json"
    plan.parent.mkdir()
    plan.write_text(json.dumps({"run": {}, "events": [{"event": "A", "start_s": 0.5, "end_s": 2.5, "expect": ["a"]}, {"event": "B", "start_s": 7.5, "end_s": 8, "expect": []}]}))
    assert A.recovery_rows(run) == []                                # the log has no boundary before the event
    steps = [(k, "clean", "STAY", 5000, 5000, 9, 0) for k in (1, 2)] + [(3, "congested", "DOWN", 5000, 2000, 4, 0), (4, "clean", "STAY", 2000, 2000, 1, 0), (5, "clean", "UP", 2000, 5000, 2, 0)]
    write(run / "publishers" / "pub", steps=steps, zero=1_000_000_000)
    plan.write_text(json.dumps({"run": {}, "events": [{"event": "A", "start_s": 2.5, "end_s": 3.5, "expect": ["a"]}, {"event": "B", "start_s": 4.8, "end_s": 5, "expect": ["a"]}]}))
    r = A.recovery_rows(run)
    assert [(x["event"], x["before_kbps"], x["recovered_s"], x["in_time"]) for x in r] == [("A", 5000, 1.5, 0)]
    plan.write_text(json.dumps({"run": {}, "events": [{"event": "A", "start_s": 2.5, "end_s": 3.5, "expect": ["a"]}]}))
    assert A.recovery_rows(run)[0]["in_time"] == 1


def test_the_plans_of_the_tests(tmp_path):
    plan, = E.plans(2)
    topology, scenario = write_plan(tmp_path, plan)
    topo = load_topology(topology)
    load_scenario(scenario, topo)
    assert len(topo.subscribers) == 30 and {p.cc_algo for p in topo.publishers.values()} == set(E.CCS)
    b1 = topo.subscribers["b1-cubic"]
    assert (b1.rate_kbps, b1.start_kbps) == (10000, 2000) and topo.publishers[b1.connects_to].abr.mode == "full"
    assert topo.publishers[topo.subscribers["b2-copa"].connects_to].abr.mode == "no_up"
    changes = {e["label"]: e["at_s"] for e in reversed(plan.scenario["events"])}
    assert changes == {"B2": 60.63, "B3": 60.63, "B5": 60.4, "B6": 60.63, "B9": 60}
    assert len(E.plans(1, simulator=True)) == 9


def test_verdicts():
    def steps(*rows):
        return pd.DataFrame(rows, columns=["t", "action", "new_kbps", "skip"])
    fine = steps((59, "STAY", 5000, 0), (61, "DOWN", 2000, 0), (62, "STAY", 2000, 0))
    assert E.verdict("b2-bbr3", fine, 1) == "right" and E.verdict("b3-bbr3", fine, 1) == "wrong"
    assert E.verdict("b2-bbr3", steps((63, "DOWN", 2000, 0)), 1) == "wrong"
    assert E.verdict("b5-copa", fine, 1) == "right" and E.verdict("b6-copa", fine, 1) == "right"
    low = steps((59, "STAY", 800, 0))
    assert E.verdict("b7-copa", low, 1) == "right" and E.verdict("b7-bbr3", low, 1) == "wrong"
    assert E.verdict("b9-copa", steps((60, "DOWN", 2000, 0), (149, "UP", 5000, 0)), 1) == "right"
    assert E.verdict("b9-copa", steps((60, "DOWN", 2000, 0), (151, "UP", 5000, 0)), 1) == "wrong"
    assert E.verdict("b10-copa", fine, 1) == "wrong" and E.verdict("b10-cubic", fine, 1) == "free"

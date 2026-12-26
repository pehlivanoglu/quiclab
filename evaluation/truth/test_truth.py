import csv
import sys
from pathlib import Path

import numpy as np
import yaml

QL = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(QL))
from evaluation.truth import common as C, gt_flowbot, gt_hayes  # noqa: E402
from quiclab.config.schema import load_topology  # noqa: E402
from quiclab.runtime import edge_interfaces  # noqa: E402

DURATION = 21


def make_run(run):
    """p - r1 - r2 - c1 and r1 - c2 for 21 s; the queue r1 -> r2 holds 80 packets from 7 s to 14 s and is empty otherwise"""
    links = [("p", "r1"), ("r1", "r2"), ("r2", "c1"), ("r1", "c2")]
    (run / "topology.yaml").write_text(yaml.safe_dump(
        {"publishers": {"p": {}}, "subscribers": {c: {"connects_to": "p"} for c in ("c1", "c2")},
         "routers": {r: {"queue_metrics": {"enabled": True}} for r in ("r1", "r2")},
         "links": [{"from": a, "to": b} for a, b in links]}))
    (run / "scenario.yaml").write_text(yaml.safe_dump({"duration_s": DURATION, "links": [], "events": []}))
    (run / "events.csv").write_text("event,applied_s,applied_mono_ns\nepoch,0,1000000000\n")
    iface = next(e.a_iface for e in edge_interfaces(load_topology(run / "topology.yaml")) if (e.a, e.b) == ("r1", "r2"))
    folder = run / "router-metrics" / "r1"
    folder.mkdir(parents=True)
    rows = []
    for k in range(DURATION * 200):
        q = 80 if 7 <= k / 200 < 14 else 0
        rows.append(f"{1_000_000_000 + k * 5_000_000},{q},{q * 1250}\n")
    (folder / f"{iface}-queue.csv").write_text("timestamp_mono_ns,queue_packets,queue_backlog_bytes\n" + "".join(rows))
    return run


def test_windowed_is_rolling_10_mean():
    t = np.arange(0, 1, 0.005)
    q = np.arange(len(t), dtype=float)
    w = gt_flowbot.windowed(t, q, t)
    assert w[0] == 0 and w[5] == np.mean(q[:6]) and w[50] == np.mean(q[41:51])


def test_nonempty_needs_every_sample():
    t = np.arange(0, 0.7, 0.005)
    q = np.ones(len(t))
    q[80] = 0                                                  # empty once in the second interval
    assert gt_hayes.nonempty(t, q, 2).tolist() == [1, 0]


def test_flowbot_rule_on_a_run(tmp_path):
    run = make_run(tmp_path)
    out = gt_flowbot.write(run, tmp_path / "f")
    data = C.load(run)
    rows = list(csv.DictReader((out / "labels.csv").open()))
    for r in rows:                                             # a label is -1 or a sampled hop on the flow's path
        assert r["label"] == "-1" or r["label"] in {C.hop_name(h) for h in data.flows[r["flow"]] if h in data.queues}
    by = {}
    for r in rows:
        by.setdefault(r["flow"], []).append(r)
    for segs in by.values():                                   # run-length rows tile the run without gaps
        assert segs[0]["start_s"] == "0.0"
        assert all(a["end_s"] == b["start_s"] for a, b in zip(segs, segs[1:]))
    full = [r for r in rows if r["label"] != "-1"]
    assert len(full) == 1 and full[0]["flow"] == "c1" and full[0]["label"] == "r1->r2"
    assert abs(float(full[0]["start_s"]) - 7) < .06 and abs(float(full[0]["end_s"]) - 14) < .06


def test_hayes_rule_on_a_run(tmp_path):
    run = make_run(tmp_path)
    out = gt_hayes.write(run, tmp_path / "h")
    links = list(csv.DictReader((out / "links.csv").open()))
    labels = list(csv.DictReader((out / "labels.csv").open()))
    stable = {(r["hop"], int(r["interval"])) for r in links if float(r["stable_share"]) >= 0.5}
    assert stable
    for r in labels:
        assert r["label"] in ("-1", "multi") or any(h == r["label"] for h, _ in stable)
    hop = {(r["flow"], float(r["start_s"])): r["label"] for r in labels}
    assert {f for (f, _), label in hop.items() if label != "-1"} == {"c1"}      # c2 does not cross the full queue
    on = [t for (f, t), label in hop.items() if f == "c1" and label == "r1->r2"]
    assert 7 <= min(on) < 11 and 13 < max(on) < 18                              # half of the last 15 intervals of 350 ms

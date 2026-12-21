import csv
import sys
from pathlib import Path

import numpy as np
import pytest

QL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(QL))
from truth import common as C, gt_flowbot, gt_hayes  # noqa: E402

FLOWBOT = QL / "baselines" / "flowbot-2023" / "runs" / "quic-sim" / "FlowBot-2023-left-4bn-50flows-s1-bbr1"
need = pytest.mark.skipif(not (FLOWBOT / "sim" / "meta.json").exists(), reason="FlowBot smoke run not on disk")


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


@need
def test_flowbot_rule_on_a_run(tmp_path):
    out = gt_flowbot.write(FLOWBOT, tmp_path / "f")
    data = C.load(FLOWBOT)
    rows = list(csv.DictReader((out / "labels.csv").open()))
    for r in rows:                                             # a label is -1 or a sampled hop on the flow's path
        assert r["label"] == "-1" or r["label"] in {C.hop_name(h) for h in data.flows[r["flow"]] if h in data.queues}
    by = {}
    for r in rows:
        by.setdefault(r["flow"], []).append(r)
    for segs in by.values():                                   # run-length rows tile the run without gaps
        assert segs[0]["start_s"] == "0.0"
        assert all(a["end_s"] == b["start_s"] for a, b in zip(segs, segs[1:]))


@need
def test_hayes_rule_on_a_run(tmp_path):
    out = gt_hayes.write(FLOWBOT, tmp_path / "h")
    links = list(csv.DictReader((out / "links.csv").open()))
    labels = list(csv.DictReader((out / "labels.csv").open()))
    stable = {(r["hop"], int(r["interval"])) for r in links if float(r["stable_share"]) >= 0.5}
    assert stable
    for r in labels:
        assert r["label"] in ("-1", "multi") or any(h == r["label"] for h, _ in stable)

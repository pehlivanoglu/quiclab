"""FlowMate against the worked examples of its papers, and on a synthetic run with two known bottlenecks."""
import csv
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flowmate as F  # noqa: E402


def test_partition_reproduces_table_1():
    table = {("f1", "f2"): (False, 0.1), ("f1", "f3"): (True, 0.6), ("f2", "f3"): (False, 0.1),
             ("f1", "f4"): (True, 0.5), ("f2", "f4"): (True, 0.7), ("f1", "f5"): (False, 0.0),
             ("f2", "f5"): (False, 0.0), ("f5", "f3"): (False, 0.0), ("f5", "f4"): (False, 0.0)}
    groups = F.partition(["f1", "f2", "f3", "f4", "f5"], lambda r, c: table[(r, c)])
    assert [sorted(g) for g in groups] == [["f1", "f3"], ["f2", "f4"], ["f5"]]


@pytest.mark.parametrize("groups,index", [
    ([{i} for i in range(1, 11)], 0.2), ([set(range(1, 11))], 0.5), ([{1, 2, 3}, {4, 5}, {6, 7, 8}, {9, 10}], 0.8),
    ([{1, 2}, {3, 4}, {5}, {6}, {7, 8}, {9, 10}], 0.6), ([set(range(1, 8)), {8, 9, 10}], 0.8),
    ([set(range(1, 10)), {10}], 0.6), ([{1, 2, 3}, {4, 5, 6, 7}, {8, 9, 10}], 0.7),
    ([{1, 2}, {3, 4}, {5, 6}, {7, 8}, {9, 10}], 0.6)])
def test_accuracy_index_reproduces_table_2(groups, index):
    assert F.accuracy_index(groups, [set(range(1, 6)), set(range(6, 11))], 10) == pytest.approx(index)


def queue(rng, duration=60.0, rate=25.0, background=400.0, service=500.0):
    """Two Poisson flows and Poisson background through one M/M/1 queue: [(send times, delays), ...]."""
    times = [np.cumsum(rng.exponential(1 / r, int(duration * r * 1.5))) for r in (background, rate, rate)]
    times = [t[t < duration] for t in times]
    t, tag = np.concatenate(times), np.concatenate([np.full(len(x), i) for i, x in enumerate(times)])
    order = np.argsort(t, kind="stable")
    t, tag, busy, delay = t[order], tag[order], 0.0, np.empty(len(t))
    for i, s in enumerate(rng.exponential(1 / service, len(t))):
        busy = max(busy, t[i]) + s
        delay[i] = busy - t[i]
    return [(times[k], delay[tag == k] + 0.02 * k) for k in (1, 2)]     # another path delay per flow: must not matter


def test_two_queues_give_two_groups(tmp_path):
    rng = np.random.default_rng(7)
    flows = dict(zip(("a1", "a2", "b1", "b2"), queue(rng) + queue(rng)))
    pub = tmp_path / "publishers" / "pub"
    pub.mkdir(parents=True)
    (tmp_path / "events.csv").write_text("event,applied_mono_ns,applied_s\nepoch,1000000000,0\n")
    (tmp_path / "scenario.yaml").write_text("duration_s: 60\n")
    for name, (sent, delay) in flows.items():
        rows = "".join(f"{int(1e6 + (s + d) * 1e6)},{int(1e6 + s * 1e6)},{int(d * 1e6)}\n" for s, d in zip(sent, delay))
        (pub / f"{name}-acks.csv").write_text("mono_us,sent_mono_us,owd_us\n" + rows)
    rows = list(csv.DictReader(F.write(tmp_path).open()))
    last = {r["client"]: r["label"] for r in rows if r["t_s"] == rows[-1]["t_s"]}
    assert last["a1"] == last["a2"] != last["b1"] == last["b2"]


def test_clients_of_several_servers_are_read_together(tmp_path):
    (tmp_path / "events.csv").write_text("event,applied_mono_ns,applied_s\nepoch,1000000000,0\n")
    for server, client in (("p1", "b"), ("p2", "a")):
        (tmp_path / "publishers" / server).mkdir(parents=True)
        (tmp_path / "publishers" / server / f"{client}-acks.csv").write_text("mono_us,sent_mono_us,owd_us\n2000000,1900000,50000\n")
    data, _ = F.load(tmp_path)
    assert list(data) == ["a", "b"] and data["a"][0][0] == pytest.approx(0.9)

"""Corrected RFC 8382 and Hayes on a synthetic run: two bottlenecks whose queues swing at different rates, one idle path.

The queues differ in frequency and skewness, not only in size: in Hayes's distance the variability is in seconds and
counts for almost nothing."""
import csv
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sbdfix as S  # noqa: E402

DURATION = 60.0


def queues(rng, t):
    """Queue delay (ms) per path."""
    fast = np.where((t % 0.7) < 0.35, 5.0, 40.0)      # crosses its mean every interval, skewness near 0
    slow = np.where((t % 10.5) < 1.05, 20.0, 160.0)   # rare dips, skewness near -0.8
    return {"a": fast, "b": slow, "idle": np.where(rng.random(len(t)) < 0.05, 5.0, 0.0)}   # empty queue, rare short spikes: skewness near 0.9


def make(run, rng, moves=()):
    """moves: (type, client, time); a client has data only while it is there"""
    pub = run / "publishers" / "pub"
    pub.mkdir(parents=True)
    names = {"a1": "a", "a2": "a", "b1": "b", "b2": "b", "c1": "idle"}
    (run / "topology.yaml").write_text("publishers: {pub: {}}\nsubscribers: {" + ", ".join(f"{n}: {{connects_to: pub}}" for n in names) + "}\n")
    (run / "scenario.yaml").write_text(f"duration_s: {DURATION}\nrouters: {{r: {{aqm: pfifo}}}}\nevents: [" + ", ".join(
        f"{{type: {k}, subscriber: {c}, at_s: {at}}}" for k, c, at in moves) + "]\n")
    (run / "events.csv").write_text("event,applied_mono_ns,applied_unix_ns,applied_s\nepoch,1000000000,1000000000,0\n")
    t = np.arange(0, DURATION, 0.005)
    q = queues(rng, t)
    for i, (n, path) in enumerate(names.items()):
        owd = (q[path] + 20 * (i + 1) + rng.normal(0, 0.05, len(t))) * 1000
        us = (1e6 + t * 1e6).astype(int)
        there = np.ones(len(t), bool)
        for k, c, at in moves:
            if c == n:
                there &= t >= at if k == "join" else t < at
        us, owd = us[there], owd[there]
        (pub / f"{n}-owd.csv").write_text("bin_mono_us,packets_timed,owd_mean_us\n" + "".join(f"{a},1,{b:.0f}\n" for a, b in zip(us, owd)))
        (pub / f"{n}-acks.csv").write_text("mono_us,newly_lost\n" + "".join(f"{a},0\n" for a in us[::4]))
        (pub / f"{n}-pkts.csv").write_text("send_mono_us\n" + "".join(f"{a}\n" for a in us))


def test_clients_are_grouped_by_their_bottleneck(tmp_path):
    make(tmp_path, np.random.default_rng(3))
    for out in S.write(tmp_path):
        rows = list(csv.DictReader(out.open()))
        lab = {r["client"]: int(r["label"]) for r in rows if r["t_s"] == rows[-1]["t_s"]}
        assert lab["a1"] == lab["a2"] != lab["b1"] == lab["b2"], (out.name, lab)
        assert lab["c1"] >= 10 ** 6, (out.name, lab)          # no bottleneck: a label of its own


def test_clients_that_come_and_go(tmp_path):
    """a1 leaves before a2 joins: there is no time when all are connected"""
    make(tmp_path, np.random.default_rng(3), [("leave", "a1", 25.0), ("join", "a2", 28.0)])
    for out in S.write(tmp_path):
        rows = list(csv.DictReader(out.open()))
        at = {}
        for r in rows:
            at.setdefault(float(r["t_s"]), {})[r["client"]] = int(r["label"])
        assert all(("a1" in x) == (t + S.T <= 25.0) for t, x in at.items())
        assert all(("a2" in x) == (t >= 28.0) for t, x in at.items())
        ready = 28 + (S.M if out.stem == "hayes" else 2 * S.M) * S.T
        assert all(x["a2"] >= 10 ** 6 for t, x in at.items() if t >= 28 and t + S.T < ready - S.T)      # warming up
        last = at[max(at)]
        assert last["b1"] == last["b2"] != last["a2"] and last["a2"] < 10 ** 6


def test_split_at_the_threshold():
    freq = {"a": 0.30, "b": 0.25, "c": 0.10}
    assert S.split_sorted(list(freq), freq.get, lambda h: S.P_F) == [["a", "b"], ["c"]]

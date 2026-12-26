#!/usr/bin/env python3
"""Read a recorded run: topology, scenario, applied events, clocks, a client's sender files and its path.

Used by the paper baselines (baselines/sbd/sbdfix.py, baselines/papersim/pooled.py, scripts/sbd_baselines.py).
One publisher per run; baselines/papersim/pooled.py extends it to several.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path

import yaml


def rows(path: Path) -> list[dict[str, str]]:
    with path.open() as f:
        return list(csv.DictReader(f))


class Run:
    def __init__(self, path: Path):
        self.path = path
        self.topology = yaml.safe_load((path / "topology.yaml").read_text())
        self.scenario = yaml.safe_load((path / "scenario.yaml").read_text())
        self.events = rows(path / "events.csv")
        epoch = self.events[0]
        assert epoch["event"] == "epoch", f"{path}: events.csv must start with epoch"
        self.epoch_mono_ns = int(epoch["applied_mono_ns"]) - round(float(epoch["applied_s"]) * 1e9)
        self.epoch_unix_ns = int(epoch["applied_unix_ns"]) - round(float(epoch["applied_s"]) * 1e9)
        self.duration = float(self.scenario["duration_s"])
        self.aqm = next(iter(self.scenario["routers"].values()))["aqm"]
        self.pub = next(iter(self.topology["publishers"]))
        self.subs = list(self.topology["subscribers"])

    def t_mono_us(self, us: float) -> float:
        return (us * 1000 - self.epoch_mono_ns) / 1e9

    def t_unix_us(self, us: float) -> float:
        return (us * 1000 - self.epoch_unix_ns) / 1e9

    def sender_file(self, sid: str, suffix: str) -> Path:
        return self.path / "publishers" / self.pub / f"{sid}-{suffix}.csv"


def path_hops(run: Run, src: str, dst: str) -> list[tuple[str, str]]:
    sub = (run.topology.get("subscribers") or {}).get(dst) or {}
    if sub.get("path") and src == sub.get("connects_to"):   # forced forward path (suite v4 T-HAYES)
        return list(zip(sub["path"], sub["path"][1:]))
    adj = defaultdict(set)
    for link in run.topology["links"]:
        adj[link["from"]].add(link["to"])
        adj[link["to"]].add(link["from"])
    prev, todo = {src: None}, [src]
    for node in todo:
        for n in sorted(adj[node]):
            if n not in prev:
                prev[n] = node
                todo.append(n)
    nodes, n = [], dst
    while n is not None:
        nodes.append(n)
        n = prev[n]
    nodes.reverse()
    return list(zip(nodes, nodes[1:]))

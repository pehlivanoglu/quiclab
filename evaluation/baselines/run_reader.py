"""Read a recorded run for the paper baselines: its clients, its clock and each client's sender files.

With several servers, every client's files come from its own server. As in both papers (FlowBot's evaluation runs every
detector on all flows of a run; Hayes groups at the sink, which sees all flows), the methods group all clients of a run
together, while each client's input stays its own server's measurement.
"""
from __future__ import annotations

import csv
from pathlib import Path

import yaml


class Run:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.topology = yaml.safe_load((self.path / "topology.yaml").read_text())
        self.scenario = yaml.safe_load((self.path / "scenario.yaml").read_text())
        with (self.path / "events.csv").open() as f:
            epoch = next(csv.DictReader(f))
        assert epoch["event"] == "epoch", f"{path}: events.csv must start with epoch"
        self.epoch_mono_ns = int(epoch["applied_mono_ns"]) - round(float(epoch["applied_s"]) * 1e9)
        self.duration = float(self.scenario["duration_s"])
        self.subs = list(self.topology["subscribers"])

    def t_mono_us(self, us: float) -> float:
        """Run time (s) of a monotonic time stamp"""
        return (us * 1000 - self.epoch_mono_ns) / 1e9

    def span(self, times: dict[str, tuple[float, float]]) -> tuple[float, float]:
        """The time the methods run over. times: first and last measurement of every client. From when all clients that are
        there from the beginning have data, until the first of those that stay to the end has none left. A client that
        joins later or leaves earlier takes part from its own first to its own last measurement. When every client joins
        later (FlowBot's scenarios), it starts with the first of them; when every client leaves earlier, it ends with the
        last of them."""
        moves = {(e["type"], e["subscriber"]) for e in self.scenario.get("events") or [] if e["type"] in ("join", "leave")}
        starts = [a for sid, (a, _) in times.items() if ("join", sid) not in moves]
        ends = [b for sid, (_, b) in times.items() if ("leave", sid) not in moves]
        return (max(starts) if starts else min(a for a, _ in times.values()),
                min(ends) if ends else max(b for _, b in times.values()))

    def sender_file(self, sid: str, suffix: str) -> Path:
        server = self.topology["subscribers"][sid]["connects_to"]
        return self.path / "publishers" / server / f"{sid}-{suffix}.csv"

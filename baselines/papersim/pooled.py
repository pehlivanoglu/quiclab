#!/usr/bin/env python3
"""Pooled view of a paper-baseline run for the project's analysis tools.

The paper baselines have several video servers. As in both papers (FlowBot's evaluation code runs every detector, its
own and Hayes', on all flows of a run; Hayes groups at the sink, which sees all flows), SBD here groups all flows of a
run together, while each flow's detector input stays its own server's (sender-side) measurement.

The analysis tools open a run through scripts/run_reader.Run, which assumes one publisher: it takes the first one and
looks for every flow's sender files and path from it. This module patches run_reader at import time (nothing on disk is
changed, no data is copied, no symlink):

  - Run.sender_file(sid, ...): publishers/<the flow's own server>/...
  - path_hops(run, run.pub, sid): the path from the flow's own server;
  - Run.aqm: also for scenario files in the per-egress router format (routers: {node: {egress: {peer: {aqm}}}}),
    which the original constructor cannot read.

Runs with one publisher and the router-level format behave exactly as before (tests: same attributes).

    python3 baselines/papersim/pooled.py servers RUN                  # servers and their flows
    python3 baselines/papersim/pooled.py run -- SCRIPT [ARGS ...]     # run a shared analysis script on the pooled view
"""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
QUICLAB = HERE.parents[1]
if str(QUICLAB / "scripts") not in sys.path:
    sys.path.insert(0, str(QUICLAB / "scripts"))
import run_reader  # noqa: E402

_ORIG_INIT = getattr(run_reader.Run.__init__, "__wrapped_original__", run_reader.Run.__init__)
_ORIG_PATH_HOPS = getattr(run_reader.path_hops, "__wrapped_original__", run_reader.path_hops)


def first_aqm(routers: dict) -> str | None:
    """The run's AQM: the router-level field (testbed format) or the first per-egress one (baseline format)."""
    for r in routers.values():
        if "aqm" in r:
            return r["aqm"]
        for q in (r.get("egress") or {}).values():
            if "aqm" in q:
                return q["aqm"]
    return None


def _init(self, path: Path):
    try:
        _ORIG_INIT(self, path)
    except KeyError as err:
        # per-egress router format: the original constructor stops at its router-level "aqm" lookup, after it set
        # path, topology, scenario, events, epoch and duration; the three fields it did not reach are set here
        if err.args != ("aqm",):
            raise
        self.aqm = first_aqm(self.scenario["routers"])
        self.pub = next(iter(self.topology["publishers"]))
        self.subs = list(self.topology["subscribers"])


def _server_of(run, sid: str) -> str:
    return (run.topology.get("subscribers") or {}).get(sid, {}).get("connects_to") or run.pub


def _sender_file(self, sid: str, suffix: str) -> Path:
    return self.path / "publishers" / _server_of(self, sid) / f"{sid}-{suffix}.csv"


def _path_hops(run, src: str, dst: str):
    if src == run.pub and dst in (run.topology.get("subscribers") or {}):
        src = _server_of(run, dst)
    return _ORIG_PATH_HOPS(run, src, dst)


_init.__wrapped_original__ = _ORIG_INIT
_path_hops.__wrapped_original__ = _ORIG_PATH_HOPS
run_reader.Run.__init__ = _init
run_reader.Run.sender_file = _sender_file
run_reader.path_hops = _path_hops


def servers(run: Path) -> dict[str, list[str]]:
    topo = yaml.safe_load((Path(run) / "topology.yaml").read_text())
    out = {p: [] for p in topo["publishers"]}
    for sid, s in topo["subscribers"].items():
        out[s["connects_to"]].append(sid)
    return out


def main(argv: list[str]) -> None:
    if argv[:1] == ["servers"] and len(argv) == 2:
        for pub, subs in servers(Path(argv[1])).items():
            print(pub, len(subs), " ".join(subs))
        return
    if argv[:2] == ["run", "--"] and len(argv) >= 3:
        script, args = argv[2], argv[3:]
        sys.argv = [script, *args]
        sys.path.insert(0, str(Path(script).resolve().parent))
        runpy.run_path(script, run_name="__main__")
        return
    sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])

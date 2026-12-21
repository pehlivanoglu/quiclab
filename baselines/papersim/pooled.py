#!/usr/bin/env python3
"""Pooled view of a paper-baseline run for the project's analysis tools.

The paper baselines have several video servers. As in both papers (FlowBot's evaluation code runs every detector, its
own and Hayes', on all flows of a run; Hayes groups at the sink, which sees all flows), SBD here groups all flows of a
run together, while each flow's detector input stays its own server's (sender-side) measurement.

The analysis tools open a run through scripts/det_eval.Run, which assumes one publisher: it takes the first one and
looks for every flow's sender files and path from it. This module patches det_eval at import time (nothing on disk is
changed, no data is copied, no symlink):

  - Run.sender_file(sid, ...): publishers/<the flow's own server>/...
  - path_hops(run, run.pub, sid): the path from the flow's own server;
  - replay (the shadow detector): once per server on that server's flows, events merged; the detector shares state
    across the flows of one process, so pooling them in one replay would let other servers' flows change a server's
    detector output;
  - Run.aqm: also for scenario files in the per-egress router format (routers: {node: {egress: {peer: {aqm}}}}),
    which the original constructor cannot read.

Runs with one publisher and the router-level format behave exactly as before (tests: same attributes, byte-identical
grouping_adapter output on two stage B2 runs).

    python3 baselines/papersim/pooled.py servers RUN                  # servers and their flows
    python3 baselines/papersim/pooled.py run -- SCRIPT [ARGS ...]     # run a shared analysis script on the pooled view
"""
from __future__ import annotations

import copy
import runpy
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
QUICLAB = HERE.parents[1]
if str(QUICLAB / "scripts") not in sys.path:
    sys.path.insert(0, str(QUICLAB / "scripts"))
import det_eval  # noqa: E402

_ORIG_INIT = getattr(det_eval.Run.__init__, "__wrapped_original__", det_eval.Run.__init__)
_ORIG_PATH_HOPS = getattr(det_eval.path_hops, "__wrapped_original__", det_eval.path_hops)
_ORIG_REPLAY = getattr(det_eval.replay, "__wrapped_original__", det_eval.replay)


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


def server_view(run, server: str):
    """A copy of `run` that holds only `server`'s flows (what that server's detector sees)."""
    v = copy.copy(run)
    v.topology = {**run.topology, "subscribers": {s: x for s, x in run.topology["subscribers"].items()
                                                  if x.get("connects_to") == server}}
    v.subs = [s for s in run.subs if s in v.topology["subscribers"]]
    v.pub = server
    return v


def _replay(run, params, samples_to=None, acks=None, grouping="topology"):
    """The detector replay emulates one server's detector, which shares state across the flows it is given: run it
    once per server on that server's flows and merge the events (grouping then sees all flows)."""
    by = {}
    for s in run.subs:
        by.setdefault(_server_of(run, s), []).append(s)
    if len(by) <= 1:
        return _ORIG_REPLAY(run, params, samples_to=samples_to, acks=acks, grouping=grouping)
    out = []
    for server in by:
        v = server_view(run, server)
        out += _ORIG_REPLAY(v, params, samples_to=samples_to,
                            acks=None if acks is None else {s: acks[s] for s in v.subs if s in acks}, grouping=grouping)
    return sorted(out, key=lambda e: e["t"])


_init.__wrapped_original__ = _ORIG_INIT
_replay.__wrapped_original__ = _ORIG_REPLAY
det_eval.replay = _replay
_path_hops.__wrapped_original__ = _ORIG_PATH_HOPS
det_eval.Run.__init__ = _init
det_eval.Run.sender_file = _sender_file
det_eval.path_hops = _path_hops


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

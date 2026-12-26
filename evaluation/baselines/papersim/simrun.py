#!/usr/bin/env python3
"""Run one paper-baseline plan in the QUIC simulation, through the simulator's own run.py / qrun.py.

    .venv/bin/python3 evaluation/baselines/papersim/simrun.py <plan folder> <out>/quic-<set>/<run> --seed N --cc CC [qrun.py options]

<plan folder> holds topology.yaml + scenario.yaml (QuicLab format) and optionally papersim.yaml:
    tcp_bg: {<ppbp event id>: {cc: TcpNewReno, mss: 1448}, ...}    # PPBP bursts sent as TCP connections
    tmix: [{id, init: <node>, acc: <node>, port, cc: TcpNewReno, file: <cvec file, relative to the plan>,
            path: [acc, ..., init] (optional: forced route, both directions)}]

The simulator's plan.py, run.py and qrun.py are imported and used as they are; only plan.build is rebuilt in memory
from its current source with three source-level edits (several publishers, forced subscriber paths emitted as path
records, one videoparams record per publisher). Every edit must match exactly once, so a change to plan.py in those
places stops the run instead of drifting. The binary is evaluation/baselines/papersim/build/papersim, rebuilt when stale.
meta.json gets a "papersim" block (stamp of the binary inputs, plan edits hash).
"""
import hashlib
import inspect
import json
import sys
import textwrap
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
QUICLAB = HERE.parents[2]
sys.path.insert(0, str(QUICLAB / "simulation" / "quic"))
sys.path.insert(0, str(HERE))
import build as B  # noqa: E402
import qrun  # noqa: E402  (imports simlab run.py as qrun.R and plan.py as qrun.R.P)

R = qrun.R
P = R.P

PLAN_EDITS = [
    ("    if len(topo.publishers) != 1:\n        raise Unsupported(\"more than one publisher\")\n", ""),
    ("        if sub.path is not None:\n            raise Unsupported(f\"forced path for {sid}\")\n",
     "        if sub.path is not None:\n            lines.append(\"path \" + kv(nodes=\",\".join(sub.path)))\n"),
    ("    gop_frames = max(1, round(pub.gop_ms * pub.fps / 1000))\n"
     "    first_sub = next(iter(topo.subscribers.values()))\n"
     "    lines.append(\"videoparams \"",
     "    for pub_id, pub in topo.publishers.items():\n"
     "      gop_frames = max(1, round(pub.gop_ms * pub.fps / 1000))\n"
     "      first_sub = next(s for s in topo.subscribers.values() if s.connects_to == pub_id)\n"
     "      lines.append(\"videoparams \""),
]


def paper_build():
    """plan.build from its current source with PLAN_EDITS applied, compiled in plan.py's namespace."""
    src = textwrap.dedent(inspect.getsource(P.build))
    for old, new in PLAN_EDITS:
        n = src.count(old)
        if n != 1:
            sys.exit(f"papersim: expected exactly one match in simlab/plan.py build() (found {n}) for:\n{old}"
                     "The simulator's plan.py changed here: adapt PLAN_EDITS in evaluation/baselines/papersim/simrun.py.")
        src = src.replace(old, new)
    ns = {}
    exec(compile(src, P.__file__ + " [papersim]", "exec"), P.__dict__, ns)
    return ns["build"], hashlib.sha256(src.encode()).hexdigest()[:16]


def with_tcp_bg(build_fn):
    def build(tb_run, *a, **k):
        lines = build_fn(tb_run, *a, **k)
        extra = Path(tb_run) / "papersim.yaml"
        tcp = (yaml.safe_load(extra.read_text()) or {}).get("tcp_bg", {}) if extra.exists() else {}
        out = []
        for ln in lines:
            if ln.startswith("bg "):
                kv = dict(w.split("=", 1) for w in ln.split()[1:])
                if kv["id"] in tcp:
                    if "ppbp" not in kv:
                        raise P.Unsupported(f"tcp_bg {kv['id']}: only PPBP events can be sent as TCP")
                    t = tcp[kv["id"]]
                    ln = ln.replace(" process=pace ", " process=tcp-ppbp ") + \
                        f" tcp_cc={t.get('cc', 'TcpNewReno')} tcp_mss={t.get('mss', 1448)}"
            out.append(ln)
        missing = set(tcp) - {dict(w.split("=", 1) for w in ln.split()[1:])["id"] for ln in lines if ln.startswith("bg ")}
        if missing:
            raise P.Unsupported(f"papersim.yaml tcp_bg ids not in the plan: {sorted(missing)}")
        nodes = {ln.split()[1][len("name="):] for ln in lines if ln.startswith("node ")}
        cfg = (yaml.safe_load(extra.read_text()) or {}) if extra.exists() else {}
        for t in cfg.get("tmix", []):
            f = (Path(tb_run) / t["file"]).resolve()
            if t["init"] not in nodes or t["acc"] not in nodes or not f.is_file():
                raise P.Unsupported(f"tmix {t['id']}: unknown node or missing file {f}")
            if "path" in t:
                if t["path"][0] != t["acc"] or t["path"][-1] != t["init"]:
                    raise P.Unsupported(f"tmix {t['id']}: path must run from acc to init")
                out.append("path " + P.kv(nodes=",".join(t["path"])))
            out.append("tmix " + P.kv(id=t["id"], init=t["init"], acc=t["acc"], port=t["port"],
                                      cc=t.get("cc", "TcpNewReno"), file=f))
        return out
    return build


def main(argv):
    stamp = B.ensure()
    build_fn, plan_hash = paper_build()
    P.build = with_tcp_bg(build_fn)
    R.BINARY = B.BIN
    sim_id = qrun.build_id

    def build_id():
        b = sim_id()
        b["papersim"] = {"stamp": stamp, "plan_edits": plan_hash}
        return b
    qrun.build_id = build_id
    qrun.main(argv)     # simlab/run.py also writes gt-flowbot / gt-hayes into the run folder


if __name__ == "__main__":
    main(sys.argv[1:])

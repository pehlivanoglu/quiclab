#!/usr/bin/env python3
"""Part A of the note 2026-11-27 12:00: K6 report. Read-only on the run folders; writes A/a.json and the tables printed.

A1 from K6/after.json (paper-v1-2026-11-26/K6/after.py), regrouped per block in the order gate, E1, E3, E2, E4.
A2 E4: packet sojourn per hop from router-trace/<iface>-packets.csv (dequeues), inside the stimulus windows (+2 s) and
   outside; the plan's shaped flags; health-check targets by the v4 rule (v3_gate.target_hops).
A3 GOP runs: frames between keyframes and keyframe spacing in publishers/pub/<sid>-frames.csv (the sender log).
A4 usability classes.
"""
import csv
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
import det_eval as d  # noqa: E402
import v3_gate as g  # noqa: E402

K = ROOT / ".runs" / "2026-11-27_0036_v4-K6"
AFTER = ROOT / "reports" / "paper-v1-2026-11-26" / "K6" / "after.json"
ORDER = ("GATE", "E1", "E3", "E2", "E4")


def a2(rd):
    run = d.Run(rd)
    plan = json.loads((rd / "v3-plan.json").read_text())
    st = [(float(x["start"]), float(x["end"])) for x in csv.DictReader(open(rd / "v3-stimuli.csv"))]
    hop_if = {r["hop"]: r["iface"] for r in csv.DictReader(open(rd / "router-trace" / "interfaces.csv"))}
    out = {}
    for n, e in plan["egress"].items():
        p = rd / "router-trace" / f"{hop_if.get(e['hop'], '?')}-packets.csv"
        a = pd.read_csv(p, usecols=["kind", "t_enq_ns", "t_deq_ns"])
        a = a[(a.kind == "dequeue") & (a.t_enq_ns > 0)]
        t = run.t_mono_us(a.t_enq_ns.values / 1e3)
        q = (a.t_deq_ns.values - a.t_enq_ns.values) / 1e6
        ins = np.zeros(len(t), bool)
        for x, y in st:
            ins |= (t >= x) & (t <= y + 2)
        calm = (t >= d.WARMUP_S) & ~ins
        out[n] = {"hop": e["hop"], "shaped": e["shaped"], "surge_p50": float(np.percentile(q[ins], 50)),
                  "surge_max": float(q[ins].max()), "calm_p99": float(np.percentile(q[calm], 99)), "calm_max": float(q[calm].max())}
    return {"run": rd.name, "hops": out, "targets": sorted(g.target_hops(plan, [])),
            "bottleneck_flag_in_plan": any("bottleneck" in e for e in plan["egress"].values())}


def a3(rd):
    run = d.Run(rd)
    gop = run.topology["publishers"]["pub"].get("gop_ms", 1000)
    res = {}
    for f in sorted((rd / "publishers" / "pub").glob("*-frames.csv")):
        x = pd.read_csv(f, usecols=["index", "keyframe", "send_us"])
        kf = x[x.keyframe == 1]           # frame index (not row position: frames the sender dropped have no row)
        res[f.name.split("-frames")[0]] = (sorted(set(np.diff(kf["index"].to_numpy()).tolist())),
                                           float(np.median(np.diff(kf.send_us.values) / 1000)))
    return {"run": rd.name, "gop_ms_planned": gop, "clients": res}


def main():
    A = json.loads(AFTER.read_text())
    out = {"A2": [], "A3": []}
    for rd in sorted(K.glob("v4-E4-*")):
        out["A2"].append(a2(rd))
    for rd in sorted(list(K.glob("v4-E1-*")) + list(K.glob("v4-E2-*")) + list(K.glob("v4-GATE-calm-*gop*"))):
        out["A3"].append(a3(rd))
    out["A1"] = A
    (Path(__file__).with_name("a.json")).write_text(json.dumps(out, indent=0, default=float))
    print("ok", len(out["A2"]), len(out["A3"]))


if __name__ == "__main__":
    main()

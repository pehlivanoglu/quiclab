#!/usr/bin/env python3
"""Min-RTT alignment check (user 2026-11-20). Two batches through the factor row builder (factor._worker: frozen
readers, frozen events, per-read groups), then a report. The frozen reader files are not touched.

    GROUPING_MINRTT=whole-run  minrtt_effect.py repro  [--jobs 2]  -> minrtt/repro-rows.jsonl   (6 runs)
    GROUPING_MINRTT=running    minrtt_effect.py causal [--jobs 2]  -> minrtt/causal-rows.jsonl  (54-run sample)
    minrtt_effect.py report                                        -> minrtt-effect.md

repro: the whole-run alignment (scripts/grouping_adapter.py switch, the behaviour before 2026-11-20); every field of the
rebuilt row must equal factor/rows.jsonl (the factor builder also checks the E1-0.5 / E0 event hashes against the A.4
rows).
causal (WHAT-IF, post-hoc): the adapter's running minimum ("running"); SETS-v1.1 (E0, the engine) takes it per onset
from the adapter's meta records. The frozen NPR reader (npr0b.py) takes one min RTT per flow (the last meta record), so
a wrapper (this file, onsets_at_causal) gives each onset its own running minimum: before the frozen reader subtracts
the flow's last value / 2, each onset's t_onset and end are moved by (last - own) / 2, so the reader's aligned time is
t_onset - own / 2. Onset shift vs whole-run = (own - whole-run minimum) / 2 (>= 0: the running minimum is never below
the whole-run one), from the flow's ack file (min_rtt_us).
"""

from __future__ import annotations

import json
import math
import os
import sys
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
MODE = sys.argv[1] if len(sys.argv) > 1 else ""
WANT = {"repro": "whole-run", "causal": "running"}.get(MODE)
if WANT and os.environ.get("GROUPING_MINRTT") != WANT:
    sys.exit(f"{MODE}: set GROUPING_MINRTT={WANT} (read by grouping_adapter at import)")

import factor  # noqa: E402  (imports diag / explain / npr paths)

OUT = HERE / "minrtt"
WITHHELD = ("L3", "L4", "L5", "L6")
REPRO = ("v4-L10-hhier-bgonoff-pfifo-r1", "v4-I1-hhier-ip6-pfifo-r1", "v4-X3-hdepth-tree16-pfifo-r3",
         "v4-A2-sburst-def-pfifo-r1", "v4-A2-sburst-def-fq_codel-r2", "v4-C1-sburst-copa-codel-r1")
SHIFTS: dict = {}


def onsets_at_causal(real):
    def f(rd, th):
        import pandas as pd
        import det_eval as d
        cfg, records, onsets = real(rd, th)
        last, cur, own = {}, {}, {}
        for kind, _t, obj in records:
            if kind == "meta":
                last[obj.flow] = obj.mrtt
                cur[obj.flow] = obj.mrtt
            elif kind == "onset":
                own[(obj.flow, round(obj.t_arrival, 9))] = cur.get(obj.flow)
        run = d.Run(rd)
        whole = {}
        for s in run.subs:
            a = pd.read_csv(run.sender_file(s, "acks"), usecols=["min_rtt_us"]).dropna()
            whole[s] = float(a.min_rtt_us.min()) / 1e6
        out, sh = [], []
        for o in onsets:
            m = own.get((o["flow"], round(o["t_arrival"], 9)))
            if m is None or cfg.align_mode != "half_mrtt":
                out.append(o)
                continue
            dlt = (last[o["flow"]] - m) / 2
            out.append({**o, "t_onset": o["t_onset"] + dlt, "end": o["end"] + dlt})
            if o["flow"] in whole:
                sh.append((m - whole[o["flow"]]) / 2)
        SHIFTS[rd.name] = sh
        return cfg, records, out
    return f


def worker(item):
    if MODE == "causal":
        import r1
        if not getattr(r1.onsets_at, "_causal", False):
            g = onsets_at_causal(r1.onsets_at)
            g._causal = True
            r1.onsets_at = g
        item = dict(item, check=None)          # events differ from the A.4 hashes by design (what-if)
    r = factor.worker(item)
    if MODE == "causal" and "error" not in r:
        sh = SHIFTS.get(item["run"], [])
        r["onset_shift"] = {"n": len(sh), "moved": sum(1 for x in sh if x > 1e-12),
                            "max_ms": max(sh, default=0.0) * 1e3,
                            "p50_ms_moved": float(sorted(x for x in sh if x > 1e-12)[len([x for x in sh if x > 1e-12]) // 2]) * 1e3
                            if any(x > 1e-12 for x in sh) else 0.0}
    r["minrtt"] = os.environ.get("GROUPING_MINRTT")
    return r


def sample():
    sc = {json.loads(x)["run"]: json.loads(x) for x in (HERE / "runs.jsonl").read_text().splitlines()}
    st = lambda run: sc.get(run) or sc.get(run.replace("ip1.2", "ip1p2")) or {}  # noqa: E731
    old = [json.loads(x) for x in (HERE / "factor" / "rows.jsonl").read_text().splitlines() if x.strip()]
    by = defaultdict(list)
    for r in old:
        if "error" in r or r["table"] not in ("main", "robustness") or r["block"] in WITHHELD \
                or st(r["run"]).get("status") != "in":
            continue
        nl = sum(1 for v in r["truth"].values() if v["level"] == "leaf")
        by[(r["table"], r["run"].rsplit("-r", 1)[0], "multi" if nl > 1 else "single" if nl == 1 else "none")].append(r)
    pick = []
    for (tab, cell, kind), R in sorted(by.items()):
        if kind == "multi":
            pick.append(min(R, key=lambda r: r["rep"])["run"])
    singles = defaultdict(list)
    for (tab, cell, kind), R in sorted(by.items()):
        if kind == "single":
            singles[(R[0]["block"], R[0]["aqm"])].append(min(R, key=lambda r: r["rep"])["run"])
    pick += [v[0] for _, v in sorted(singles.items())][:15]
    return pick


def run_batch(names, out, jobs):
    items = {r["run"]: r for r in factor.items()}
    todo = [items[n] for n in names]
    OUT.mkdir(exist_ok=True)
    done = set()
    if out.exists():
        done = {json.loads(x)["run"] for x in out.read_text().splitlines() if x.strip() and '"error"' not in x}
    todo = [t for t in todo if t["run"] not in done]
    print(f"{MODE}: {len(todo)} runs ({len(done)} done), GROUPING_MINRTT={os.environ.get('GROUPING_MINRTT')}", flush=True)
    with out.open("a") as fh, Pool(jobs, maxtasksperchild=1) as pool:
        for i, r in enumerate(pool.imap(worker, todo), 1):
            fh.write(json.dumps(r, default=lambda o: None if isinstance(o, float) and not math.isfinite(o)
                                else sorted(o) if isinstance(o, (set, frozenset)) else str(o)) + "\n")
            fh.flush()
            print(f"  {i}/{len(todo)} {r['run']}{' ERROR ' + r['error'] if 'error' in r else ''}", flush=True)


def main(argv):
    jobs = int(argv[argv.index("--jobs") + 1]) if "--jobs" in argv else 2
    if MODE == "repro":
        run_batch(REPRO, OUT / "repro-rows.jsonl", jobs)
    elif MODE == "causal":
        run_batch(sample(), OUT / "causal-rows.jsonl", jobs)
    elif MODE == "sample":
        s = sample()
        print(len(s), s)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

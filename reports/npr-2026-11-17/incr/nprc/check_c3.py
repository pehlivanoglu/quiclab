#!/usr/bin/env python3
"""Check before a mark version c3 (user 2026-11-23): congested members that D3 marks 0 in events with several leaves
congested (window rule), simulation 1000-client run and the 100-client runs. Read-only; refine/vote4/check_c3.md.

Per (event, member marked 0 by the D3 delay rule; c-D3 marks):
  alarm state at the event's t0, first matching class: alarm on at t0; alarm ended within the last 1 / 2 / 5 s
  before t0; alarm starts later in the same episode (episode = the plan window of the client's own leaf, or of 'up',
  that covers t0 under the window rule, until its end + 0.5 s); no alarm in the whole episode; other (ended more
  than 5 s before t0 and none later in the episode);
  how long its own leaf (or 'up') had already been congested at t0 (t0 - window start; 0 when the window starts
  inside the event window);
  its delay (the detector's F1): level over the D3 baseline window (median) minus its calm level (median F1 over its
  ticks outside every window of its leaf and of 'up', +1 s collar), and its rise over the D3 span (max - baseline
  median), in ms. 'already high and flat' (FLAG, my thresholds, the user decides): baseline above the client's calm
  p90 and rise below 1 ms; 'unchanged' : baseline at or below calm p90 and rise below 1 ms; else 'rose'.
"""
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
os.environ.setdefault("DM_INPUT", "f1")
import refine_eval as RE  # noqa: E402

ROOT = HERE.parents[3]
OUT = HERE / "refine" / "vote4"


def pct(x, ps=(10, 50, 90)):
    x = np.asarray([v for v in x if v is not None and np.isfinite(v)], float)
    return " / ".join(f"{np.percentile(x, p):.2f}" for p in ps) if len(x) else "-"


def one(rd):
    import dm_eval as E
    import dm_sim as DS
    import sim_groups as SG
    load = DS.load(rd)
    names, T, Q, spans = load
    idx = {c: i for i, c in enumerate(names)}
    gop = DS.gop_of(rd)
    st = E.SETTINGS["D3"]
    clients, events, leaves, hot, own, marks = RE.sim_inputs(rd, load)
    w = json.loads(SG.read_text(rd / "grouping" / "windows.json"))
    leaf_of = {c: n for n, m in leaves.items() for c in m}
    cs = set(clients)
    K = Q.shape[1]
    tk = np.arange(K) * T
    # calm level per client
    calm = {}
    for c in clients:
        m = np.ones(K, bool)
        for x in w:
            if x["target"] in ("up", leaf_of[c]):
                m &= ~((tk >= x["start"]) & (tk <= x["end"] + 1.0))
        q = Q[idx[c]][m]
        q = q[~np.isnan(q)]
        calm[c] = (float(np.median(q)), float(np.percentile(q, 90))) if len(q) else (np.nan, np.nan)
    res = []
    for i, e in enumerate(events):
        t0 = e["t0"]
        act = [x for x in w if (x["start"] <= t0 <= x["end"] + 0.5 or t0 < x["start"] <= t0 + 0.5)
               and (x["target"] == "up" or x["target"] in leaves)]
        ns = {x["target"] for x in act}
        if "up" in ns:
            continue
        mem = set().union(*[leaves[n] for n in ns]) if ns else set()
        if sum(1 for m in leaves.values() if m <= mem) < 2:
            continue
        zeros = marks["c-D3"][i][1] & mem
        if not zeros:
            continue
        cl = e["close"]
        open_ends = [b for c in e["ones"] for a, b in spans.get(c, []) if a <= cl <= b]
        end = {"w": cl, "alarm": min(max(open_ends), t0 + 10.0) if open_ends else cl}[st["span"]]
        b_end = t0 - st["lag"] * gop
        b0, b1 = max(0, int((b_end - st["bg"] * gop) / T)), max(0, int(b_end / T))
        s1 = int(end / T) + 1
        for c in zeros:
            ep = [x for x in act if x["target"] == leaf_of[c]]
            ep_s = min(x["start"] for x in ep)
            ep_e = max(x["end"] for x in ep) + 0.5
            sp = spans.get(c, [])
            if any(a <= t0 <= b for a, b in sp):
                cls = "alarm on at t0"
            else:
                before = [t0 - b for a, b in sp if b < t0]
                d = min(before) if before else None
                if d is not None and d <= 1:
                    cls = "ended <= 1 s before t0"
                elif d is not None and d <= 2:
                    cls = "ended 1-2 s before t0"
                elif d is not None and d <= 5:
                    cls = "ended 2-5 s before t0"
                elif any(t0 < a <= ep_e for a, b in sp):
                    cls = "starts later in the episode"
                elif not any(a <= ep_e and b >= ep_s for a, b in sp):
                    cls = "no alarm in the whole episode"
                else:
                    cls = "other (ended > 5 s before t0)"
            q = Q[idx[c]]
            base = q[b0:b1]
            base = base[~np.isnan(base)]
            span = q[b1:s1]
            span = span[~np.isnan(span)]
            bm = float(np.median(base)) if len(base) else np.nan
            rise = float(np.max(span) - bm) if len(span) and len(base) else np.nan
            cm, c90 = calm[c]
            kind = "rose" if not (rise < 1.0) else ("already high and flat" if bm > c90 else "unchanged")
            res.append({"cls": cls, "cong_s": max(0.0, t0 - ep_s), "base_minus_calm": bm - cm, "rise": rise,
                        "kind": kind, "size": len(leaves[leaf_of[c]])})
    return {"run": rd.name, "clients": len(clients), "rows": res}


def main():
    from multiprocessing import Pool
    runs = [p.parent.parent for p in sorted((ROOT / "simulation" / "runs" / "stageC-quic").rglob("qdelay-ticks.npz"))]
    runs = [r for r in runs if "-n100-" in r.name or "-n1000-" in r.name]
    with Pool(2) as p:
        out = p.map(one, runs)
    L = ["# Check before c3: congested members that D3 marks 0, events with several leaves congested (user 2026-11-23)\n",
         __doc__.split("\n\n", 1)[1].strip() + "\n"]
    for title, sel in (("simulation, 1000 clients", lambda r: r["clients"] == 1000),
                       ("simulation, 100 clients (16 runs)", lambda r: r["clients"] == 100)):
        rows = [x for r in out if sel(r) for x in r["rows"]]
        n = len(rows)
        L += [f"## {title}: {n} (event, member) pairs\n", "| alarm state at t0 | n | share | own leaf congested at t0, s p10 / p50 / p90 | "
              "baseline minus calm level, ms p10 / p50 / p90 | rise over the span, ms p10 / p50 / p90 | rose / high and flat / unchanged |",
              "|---|---|---|---|---|---|---|"]
        by = defaultdict(list)
        for x in rows:
            by[x["cls"]].append(x)
        for k in ("alarm on at t0", "ended <= 1 s before t0", "ended 1-2 s before t0", "ended 2-5 s before t0",
                  "starts later in the episode", "no alarm in the whole episode", "other (ended > 5 s before t0)"):
            v = by.get(k, [])
            if not v:
                continue
            kc = Counter(x["kind"] for x in v)
            L.append(f"| {k} | {len(v)} | {len(v) / n:.3f} | {pct([x['cong_s'] for x in v])} | "
                     f"{pct([x['base_minus_calm'] for x in v])} | {pct([x['rise'] for x in v])} | "
                     f"{kc['rose'] / len(v):.2f} / {kc['already high and flat'] / len(v):.2f} / {kc['unchanged'] / len(v):.2f} |")
        kc = Counter(x["kind"] for x in rows)
        L.append(f"| all | {n} | 1.000 | {pct([x['cong_s'] for x in rows])} | {pct([x['base_minus_calm'] for x in rows])} | "
                 f"{pct([x['rise'] for x in rows])} | {kc['rose'] / max(n, 1):.2f} / {kc['already high and flat'] / max(n, 1):.2f} / "
                 f"{kc['unchanged'] / max(n, 1):.2f} |\n")
    (OUT / "check_c3.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()

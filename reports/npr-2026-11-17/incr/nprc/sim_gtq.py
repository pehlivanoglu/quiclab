#!/usr/bin/env python3
"""Stage C: the delay-matrix rate table with GT-Q labels (user 2026-11-22, item 2; PROVISIONAL settings).
Input of the delay matrices: the detector's F1 from sim/qdelay-ticks.npz (dm_sim.py). Truth (scoring only):
grouping/windows.json (plan) and truth/gtq.csv(.zst) (the simulation session's GT-Q: per flow, resource = hop, t0 / t1
on the run clock). Read-only.

    sim_gtq.py   -> sim-gtq.md

Labels per (event, client), as the emulation's dm_rates.py:
  member          a plan window of the client's leaf, or of 'up' (every client is behind it), contains t0 (+ 0.5 s);
  stimulus elsewhere   not a member, but some window contains t0 (another leaf is stimulated);
  own GT-Q only   no window contains t0, but a forward GT-Q episode of the client overlaps [t0 - 0.5 s, span end of D1]
                  (FLAG: any episode; reported also by its resource: shared up link r1->r2 or the client's leaf link);
  calm            none of these, and the client's leaf is traced (only sampled leaves are traced: L10 l01-l03, L50
                  l01-l02, L100 l01, uneven l01 / l04 / l07; a client of an untraced leaf has up-link rows only, so
                  its leaf state is unknown and it is labelled apart, never calm). Gray GT-Q intervals are not removed
                  (FLAG: any episode counts as congestion here).
For calm clients marked 1 under D1, against calm clients marked 0: the reference's rise (ms), the client's own rise
(p90 over the span minus the baseline median, ms), carry and slope (D1 features), p10 / p50 / p90.
"""
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import dm_eval as E  # noqa: E402
import dm_sim as DS  # noqa: E402
import sim_groups as SG  # noqa: E402

ROOT = HERE.parents[3]
SETS = ("alarm", "D1", "D2", "D3")
LABS = ("member", "stimulus elsewhere, own GT-Q episode (up link)", "stimulus elsewhere, own GT-Q episode (leaf link)",
        "stimulus elsewhere, no own GT-Q episode, leaf traced", "stimulus elsewhere, no own GT-Q episode, leaf not traced", "own GT-Q only (up link)", "own GT-Q only (leaf link)", "calm",
        "no window, leaf not traced (state unknown)")


def gtq(rd):
    p = rd / "truth" / "gtq.csv"
    txt = SG.read_text(p)
    from io import StringIO
    g = pd.read_csv(StringIO(txt))
    g = g[g["direction"] == "forward"]
    out = defaultdict(list)
    for f, r, a, b, s in zip(g["flow"], g["resource"], g["t0"], g["t1"], g["max_sojourn_ms"]):
        out[f].append((float(a), float(b), str(r), float(s)))
    return out


def d1_features(names, T, Q, spans, e, clients, gop):
    """D1 features of every client for one event (as dm_sim.build_matrix, no leave-one-out): rise of R, own rise,
    carry, slope."""
    idx = {c: i for i, c in enumerate(names)}
    st = E.SETTINGS["D1"]
    ones = [c for c in e["ones"] if c in idx]
    if not ones:
        return None
    t_on, cl = e["t0"], e["close"]
    open_ends = [b for c in e["ones"] for a, b in spans.get(c, []) if a <= cl <= b]
    end = min(max(open_ends), t_on + 10.0) if open_ends else cl
    b_end = t_on - st["lag"] * gop
    b0, b1 = max(0, int((b_end - st["bg"] * gop) / T)), max(0, int(b_end / T))
    s1 = int(end / T) + 1
    A = Q[[idx[c] for c in ones], b0:s1]
    with np.errstate(all="ignore"), __import__("warnings").catch_warnings():
        __import__("warnings").simplefilter("ignore")
        R = np.nanmedian(A, axis=0)
        cnt = np.sum(~np.isnan(A), axis=0)
        R[cnt < max(1, math.ceil(len(ones) / 2))] = np.nan
        Qs = Q[[idx[c] for c in clients], b0:s1]
        n, slope, z, sd, carry, rel = DS.feats_vec(Qs, R, b1 - b0)
        nb = b1 - b0
        rb = R[:nb][~np.isnan(R[:nb])]
        rise = float(np.nanmax(R[nb:]) - np.median(rb)) if len(rb) and not np.all(np.isnan(R[nb:])) else np.nan
        own = np.nanpercentile(Qs[:, nb:], 90, axis=1) - np.nanmedian(Qs[:, :nb], axis=1)
    return {"rise": rise, "own": own, "carry": carry, "slope": slope, "z": z, "end": end}


def main():
    L = ["# Stage C: delay-matrix rates with GT-Q labels (2026-11-22, PROVISIONAL)\n", __doc__.split("\n\n", 1)[1].strip() + "\n"]
    pooled = defaultdict(lambda: defaultdict(Counter))
    calm_feat = defaultdict(lambda: defaultdict(list))
    for rd in sorted(p.parent.parent for p in (ROOT / "simulation" / "runs").rglob("qdelay-ticks.npz")):
        if not (rd / "truth").is_dir() or not ((rd / "truth" / "gtq.csv").exists() or (rd / "truth" / "gtq.csv.zst").exists()):
            continue
        clients, events, leaves = SG.setup(rd)
        names, T, Q, spans = DS.load(rd)
        gop = DS.gop_of(rd)
        mats, _ = DS.build_matrix(names, T, Q, spans, events, clients, gop, ("D1", "D2", "D3"))
        w = json.loads(SG.read_text(rd / "grouping" / "windows.json"))
        G = gtq(rd)
        leaf_of = {c: n for n, m in leaves.items() for c in m}
        # only sampled leaves are traced (simulation session 2026-11-22): a leaf with no leaf-link row is not traced
        traced = {leaf_of.get(f) for f, eps in G.items() if any(x[2] != "r1->r2" for x in eps)}
        cnt = defaultdict(Counter)
        for i, e in enumerate(events):
            hot = {x["target"] for x in w if x["start"] <= e["t0"] <= x["end"] + 0.5}
            feats = d1_features(names, T, Q, spans, e, clients, gop)
            end = feats["end"] if feats else e["close"]
            for j, c in enumerate(clients):
                if leaf_of.get(c) in hot or "up" in hot:
                    lab = "member"
                elif hot:
                    ep = [x for x in G.get(c, []) if x[0] < end and x[1] > e["t0"] - 0.5]
                    if ep:
                        lab = ("stimulus elsewhere, own GT-Q episode (up link)" if any(x[2] == "r1->r2" for x in ep)
                               else "stimulus elsewhere, own GT-Q episode (leaf link)")
                    elif leaf_of.get(c) in traced:
                        lab = "stimulus elsewhere, no own GT-Q episode, leaf traced"
                    else:
                        lab = "stimulus elsewhere, no own GT-Q episode, leaf not traced"
                else:
                    ep = [x for x in G.get(c, []) if x[0] < end and x[1] > e["t0"] - 0.5]
                    if ep:
                        lab = "own GT-Q only (up link)" if any(x[2] == "r1->r2" for x in ep) else "own GT-Q only (leaf link)"
                    elif leaf_of.get(c) in traced:
                        lab = "calm"
                    else:
                        lab = "no window, leaf not traced (state unknown)"
                for s in SETS:
                    if s == "alarm":
                        m = 1 if c in e["ones"] else ("NA" if c in e["na"] else 0)
                    else:
                        E_ = mats[s][i]
                        m = 1 if c in E_["ones"] else ("NA" if c in E_["na"] else 0)
                    cnt[(lab, s)][m] += 1
                    pooled[("L10" if "L10" in rd.name else "uneven" if "uneven" in rd.name else "L50/L100", lab)][s][m] += 1
                if lab == "calm" and feats is not None:
                    E_ = mats["D1"][i]
                    m = 1 if c in E_["ones"] else ("NA" if c in E_["na"] else 0)
                    if m != "NA":
                        key = "calm marked 1" if m == 1 else "calm marked 0"
                        for k in ("own", "carry", "slope"):
                            v = feats[k][j]
                            if np.isfinite(v):
                                calm_feat[key][k].append(float(v))
                        if np.isfinite(feats["rise"]):
                            calm_feat[key]["rise"].append(feats["rise"])
        L.append(f"## {rd.name}\n")
        L.append("| label | n | " + " | ".join(f"{s}: 1 / 0 / NA" for s in SETS) + " |")
        L.append("|---" * (2 + len(SETS)) + "|")
        for lab in LABS:
            n = sum(cnt[(lab, "D1")].values())
            if not n:
                continue
            L.append(f"| {lab} | {n} | " + " | ".join(
                " / ".join(f"{cnt[(lab, s)][v] / n:.2f}" for v in (1, 0, "NA")) for s in SETS) + " |")
        L.append("")
    L.append("## Pooled by run type\n")
    L.append("| runs | label | n | " + " | ".join(f"{s}: 1 / 0 / NA" for s in SETS) + " |")
    L.append("|---" * (3 + len(SETS)) + "|")
    for (rt, lab) in sorted(pooled, key=lambda z: (z[0], LABS.index(z[1]))):
        d = pooled[(rt, lab)]
        n = sum(d["D1"].values())
        L.append(f"| {rt} | {lab} | {n} | " + " | ".join(
            " / ".join(f"{d[s][v] / n:.2f}" for v in (1, 0, "NA")) for s in SETS) + " |")
    L.append("")
    L.append("## Calm clients under D1: what is in their delay (p10 / p50 / p90)\n")
    L.append("| set | n | reference rise ms | own rise ms | carry | slope |")
    L.append("|---|---|---|---|---|---|")
    for key in ("calm marked 1", "calm marked 0"):
        d = calm_feat[key]
        q = lambda v: " / ".join(f"{np.percentile(v, p):.2f}" for p in (10, 50, 90)) if v else "-"  # noqa: E731
        L.append(f"| {key} | {len(d['carry'])} | {q(d['rise'])} | {q(d['own'])} | {q(d['carry'])} | {q(d['slope'])} |")
    L.append("")
    (HERE / "sim-gtq.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[-40:]))


if __name__ == "__main__":
    main()

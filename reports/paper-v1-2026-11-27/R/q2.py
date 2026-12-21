#!/usr/bin/env python3
"""Answer "K table and hytb" (items 1-5). Reading only: rows with the end entry (cache root, S2C_END=1), rgrp-out, the
rebuilt n = 6 event lists, the frozen GroupingV2 replayed on the 8 hytb runs (seconds), and the run folders' sender ACK
logs (min RTT, read only) to align onsets as the event builder does (S2E/arrspread.one).

    q2.py   -> R/q2.md, R/q2.json
"""
import json
import pickle
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(HERE), str(P1 / "S2B"), str(P1 / "S2C"), str(P1 / "S2D"), str(P1 / "S2E"), str(P1 / "C8"), str(P1)]
import s2b  # noqa: E402
import arrspread as A  # noqa: E402
import hytb as H  # noqa: E402
import byk  # noqa: E402

ROOT = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
POOLED = ("emulation", "emulation, held-out")
SPLIT = [("bdp05-pfifo-r1", "a"), ("bdp05-pfifo-r1", "b"), ("bdp05-pfifo-r2", "a"), ("bdp1-pfifo-r1", "a"), ("bdp2-pfifo-r1", "b")]


# ---------------------------------------------------------------- items 2 and 4: pooled cells with the outside share
def cells(rs, m, k):
    """k int: leaves with >= k own events right after the k-th; k None: each leaf's last own event; k 0: end of run.
    outside = share of the leaf's clients the method leaves unplaced (ownsnap field 5), weighted by leaf size."""
    p = rr = w = a = ex = up = 0.0
    n = nex = 0
    for r in rs:
        if m not in r["methods"]:
            continue
        for leaf, snap in r["methods"][m]["ownsnap"].items():
            own = [int(x) for x in snap if x != "0"]
            if k is None:
                if not own:
                    continue
                kk = str(max(own))
            else:
                kk = str(k)
            if kk not in snap:
                continue
            e = snap[kk]
            sz = r["leaves"][leaf]
            p += sz * e[2]
            rr += sz * e[1]
            w += sz
            a += sz * e[6]
            up += sz * e[5]
            ex += sz * bool(e[0])
            n += 1
            nex += bool(e[0])
    if not w:
        return None
    P, Rc = p / w, rr / w
    return {"F1": 2 * P * Rc / (P + Rc) if P + Rc else 0.0, "ARI": a / w, "exact": nex, "leaves": n, "exact_share": ex / w,
            "outside": up / w}


def frag_outside(rs, m):
    """end of run, strict: clients of the run in no reported group of >= 2 / clients (frag, all clients of the run)"""
    o = sum(r["methods"][m]["frag"]["outside"] for r in rs if m in r["methods"])
    c = sum(r["methods"][m]["frag"]["clients"] for r in rs if m in r["methods"])
    return o / c if c else None


# ---------------------------------------------------------------- item 3: last own event vs end of the run
def last_own_gap(rs):
    gaps = []
    for r in rs:
        m = json.loads(next(x for x in open(s2b.BUILD6) if f'"run": "{r["run"]}"' in x))
        ev = pickle.loads(Path(m["cache"]).read_bytes())["events"]
        end = r["duration"]
        for leaf, snap in r["methods"]["v2"]["ownsnap"].items():
            own = [int(x) for x in snap if x != "0"]
            if not own:
                continue
            i = snap[str(max(own))][3]           # event index + 1 of the leaf's last own event
            gaps.append((end - ev[i - 1][1], end - ev[-1][1]))
    return gaps


# ---------------------------------------------------------------- item 1: cuts inside the 5 split leaves
def aligned(run, path):
    """the event builder's events with member onsets aligned by half the running min RTT (arrspread.one, unchanged)"""
    bare = run.split("-", 2)[2] if run.startswith("HO-") else run
    spans = json.loads((ROOT / "s2f" / "spans" / f"{bare}.json").read_text())
    rd = A.resolve(path)
    R = A.d.Run(rd)
    clients = [s for s in R.subs if s != "sub-ctrl" and R.sender_file(s, "acks").exists()]
    ded, seen = [], set()
    for s in R.subs:
        for a, b, o in spans.get(s, []):
            if a >= A.d.WARMUP_S and (s, round(o, 9)) not in seen:
                seen.add((s, round(o, 9)))
                ded.append({"flow": s, "t_arrival": a, "t_onset": o, "end": b})
    half = {}
    for s in clients:
        x = pd.read_csv(R.sender_file(s, "acks"), usecols=["mono_us", "min_rtt_us"]).dropna()
        t = R.t_mono_us(x.mono_us.values)
        idx = np.argsort(t, kind="stable")
        ts, v = t[idx], np.minimum.accumulate(x.min_rtt_us.values[idx].astype(float)) / 1e6
        mine = [o for o in ded if o["flow"] == s]
        tl = mine[-1]["t_arrival"] if mine else None
        half[s] = (float(v[max(int(np.searchsorted(ts, tl, side="right")) - 1, 0)]) if tl is not None else float(v[0])) / 2
    ons = sorted(({"flow": o["flow"], "t": o["t_onset"] - half[o["flow"]], "arr": o["t_arrival"]}
                  for o in ded if o["flow"] in half), key=lambda o: (o["t"], o["flow"]))
    return A.form(ons), ons


def cuts(item):
    import grouping_v2 as V2
    import t1b_q5 as Q5
    sset, det, run, cache, path = item
    d, own = Q5.plan_own(item)
    marks, events = d["marks"], d["events"]
    leaves = {n: set(m) for n, m in d["leaves"].items()}
    ev_al, ons = aligned(run, path)
    assert len(ev_al) == len(events), (run, len(ev_al), len(events))
    G = V2.GroupingV2(d["clients"])
    Rd = G.R
    first = {}
    before = 0
    for i, (ins, outs, na) in enumerate(marks):
        G.add(set(ins), set(outs), set(na))
        for ev, kind, side, n, k, extra in Rd.cutlog[before:]:
            other = set((extra or {}).get("o", set())) | set((extra or {}).get("rest", set())) if kind == "hard" else set((extra or {}).get("rest", set()))
            for ln, m in leaves.items():
                if ln not in first and (set(side) & m) and (other & m):
                    t0, close, _n = events[i]
                    mem = ev_al[i]["m"]
                    cl = {}
                    for c in sorted(m):
                        st = "marked" if c in ins else "not affected" if c in outs else "na" if c in na else "-"
                        x = {"mark": st, "side": "cut" if c in side else "rest" if c in other else "-"}
                        if c in mem:
                            x["onset_rel_s"] = round(mem[c]["t"] - t0, 3)
                            x["alarm_rel_close_s"] = round(mem[c]["arr"] - close, 3)
                        if st != "marked":
                            nxt = next((o for o in ons if o["flow"] == c and o["arr"] > close), None)
                            if nxt is not None:
                                x["next_onset_rel_t0_s"] = round(nxt["t"] - t0, 3)
                                x["next_alarm_rel_close_s"] = round(nxt["arr"] - close, 3)
                                x["late"] = bool(nxt["t"] <= close)
                        cl[c] = x
                    first[ln] = {"event": i + 1, "t0": round(t0, 3), "close": round(close, 3), "rule": kind, "n": n, "k": k,
                                 "own_event_of": sorted(own[i]), "clients": cl}
        before = len(Rd.cutlog)
    # end of run: the blocks holding each leaf's clients and the merge score of every pair of them
    S = G.M.scores(Rd)
    ends = {}
    for ln, m in leaves.items():
        bs = sorted({Rd.of[c] for c in m if c in Rd.of})
        pairs = []
        for a_ in range(len(bs)):
            for b_ in range(a_ + 1, len(bs)):
                x, y = bs[a_], bs[b_]
                sc = S.get((x, y)) or S.get((y, x))
                if sc is None:
                    pairs.append({"blocks": [sorted(Rd.block[x]), sorted(Rd.block[y])], "nAB": 0, "jaccard": 0.0, "lower_bound": 0.0})
                else:
                    _mn, lb, nab, na_, nb_ = sc
                    pairs.append({"blocks": [sorted(Rd.block[x]), sorted(Rd.block[y])], "nAB": nab, "nA": na_, "nB": nb_,
                                  "jaccard": round(nab / (na_ + nb_ - nab), 3) if na_ + nb_ - nab else 0.0, "lower_bound": round(lb, 3)})
        ends[ln] = pairs
    return run, first, ends


def main():
    out, L = {}, []
    rows = {"emu": byk.load(ROOT / "s2c" / "rows-emu-end.jsonl")[0], "arr": byk.load(ROOT / "s2f" / "rows-arr-end.jsonl")[0]}
    # items 2 and 4
    L += ["## Item 2. Reading instant: each leaf's last own event against the end of the run", "",
          "| method | F1 last own / end | ARI a last own / end | exact last own / end | outside last own / end | outside at end, strict (all clients, no group of >= 2) |",
          "|---|---|---|---|---|---|"]
    t2 = []
    for m, src, lab in byk.METHODS:
        a, e = cells(rows[src], m, None), cells(rows[src], m, 0)
        so = frag_outside(rows[src], m)
        L.append(f"| {lab} | {a['F1']:.3f} / {e['F1']:.3f} | {a['ARI']:.3f} / {e['ARI']:.3f} | {a['exact']}/{a['leaves']} / "
                 f"{e['exact']}/{e['leaves']} | {a['outside']:.3f} / {e['outside']:.3f} | {so:.3f} |")
        t2.append({"method": lab, "last_own": a, "end": e, "strict_outside_end": so})
    out["item2"] = t2
    L += ["", "## Item 4. Outside share (the leaf's clients left unplaced, size-weighted) at k", "",
          "| method | k = 1 | k = 3 | k = 5 | k = 10 |", "|---|---|---|---|---|"]
    t4 = []
    for m, src, lab in byk.METHODS:
        v = [cells(rows[src], m, k) for k in (1, 3, 5, 10)]
        L.append(f"| {lab} | " + " | ".join(f"{x['outside']:.3f}" for x in v) + " |")
        t4.append({"method": lab, **{str(k): x["outside"] for k, x in zip((1, 3, 5, 10), v)}})
    out["item4"] = t4
    # item 3
    g = last_own_gap(rows["emu"])
    lo = np.array([a for a, _ in g])
    le = np.array([b for _, b in g])
    out["item3"] = {"leaves": len(g), "last_own_more_than_10s_before_run_end": int((lo > 10).sum()),
                    "share": float((lo > 10).mean()), "gap_p50_p90": [float(np.percentile(lo, 50)), float(np.percentile(lo, 90))],
                    "last_event_to_run_end_p50_p90": [float(np.percentile(le, 50)), float(np.percentile(le, 90))],
                    "last_own_more_than_10s_before_last_event": int(((lo - le) > 10).sum())}
    x = out["item3"]
    L += ["", "## Item 3. Last own event against the end of the run", "",
          f"Leaves with >= 1 own event: {x['leaves']}. Last own event's close more than 10 s before the run's end: "
          f"{x['last_own_more_than_10s_before_run_end']} ({x['share']:.3f}); gap p50 / p90 {x['gap_p50_p90'][0]:.1f} / "
          f"{x['gap_p50_p90'][1]:.1f} s. The run's last event closes p50 / p90 {x['last_event_to_run_end_p50_p90'][0]:.1f} / "
          f"{x['last_event_to_run_end_p50_p90'][1]:.1f} s before the run's end. Last own event more than 10 s before the "
          f"run's last event: {x['last_own_more_than_10s_before_last_event']}."]
    # item 5
    rg = json.loads((ROOT / "rgrp" / "rgrp-out.json").read_text())
    acc = {key: [0.0, 0.0] for key in ("ari_v2", "ari_r1", "ari_rem")}
    for r in rg["replay"]:
        if "error" in r:
            continue
        for leaf, ks in r["per_leaf_k"].items():
            x = ks.get("1")
            if x:
                for key in acc:
                    acc[key][0] += x["size"] * x[key]
                    acc[key][1] += x["size"]
    out["item5"] = {k: v[0] / v[1] for k, v in acc.items()}
    L += ["", "## Item 5. ARI (a) at k = 1 (frozen GroupingV2 replay, rgrp-out)", "",
          f"ours (reader + merge + rule 3) {out['item5']['ari_v2']:.3f}; reader alone {out['item5']['ari_r1']:.3f}; "
          f"reader + rule 3 {out['item5']['ari_rem']:.3f}. No row exists for reader + merge without rule 3."]
    # item 1
    its = {i[2]: i for i in H.items()}
    res = {}
    for key in sorted({k for k, _ in SPLIT}):
        run = next(r for r in its if r.endswith(key))
        _r, first, ends = cuts(its[run])
        res[run] = {"first_cut": first, "end_pairs": ends}
    out["item1"] = res
    L += ["", "## Item 1. hytb: the first cut inside each split leaf, and the merge score of its parts at the end", ""]
    for key, leaf in SPLIT:
        run = next(r for r in res if r.endswith(key))
        f = res[run]["first_cut"].get(leaf)
        L.append(f"### {run}, leaf {leaf}")
        if f is None:
            L.append("no cut inside the leaf found")
            continue
        L.append(f"first cut after event {f['event']} (t0 {f['t0']} s, close {f['close']} s), rule {f['rule']}, block judged n = "
                 f"{f['n']}, marked k = {f['k']}; own event of leaves {f['own_event_of']}")
        L += ["", "| client | mark | side | onset - t0 (s) | alarm - close (s) | next onset - t0 (s) | next alarm - close (s) | late |",
              "|---|---|---|---|---|---|---|---|"]
        for c, x in f["clients"].items():
            L.append(f"| {c} | {x['mark']} | {x['side']} | {x.get('onset_rel_s', '-')} | {x.get('alarm_rel_close_s', '-')} | "
                     f"{x.get('next_onset_rel_t0_s', '-')} | {x.get('next_alarm_rel_close_s', '-')} | {x.get('late', '-')} |")
        L += ["", "| parts at the end | events co-marked nAB | nA / nB | Jaccard | lower bound (needs >= 0.5) |", "|---|---|---|---|---|"]
        for p in res[run]["end_pairs"][leaf]:
            L.append(f"| {p['blocks'][0]} + {p['blocks'][1]} | {p['nAB']} | {p.get('nA', '-')} / {p.get('nB', '-')} | "
                     f"{p['jaccard']} | {p['lower_bound']} |")
        L.append("")
    (HERE / "q2.json").write_text(json.dumps(out, indent=1, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else str(o)))
    (HERE / "q2.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()

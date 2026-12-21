#!/usr/bin/env python3
"""Client heterogeneity before any new null (user 2026-11-22, item 3 a-c). Stored rows only; read-only.

    het2.py   -> het2.md, het-rates-plan.json, het-rates-comb.json, het-rates-m2.json

Inputs: the 263 development runs (npr-step0b rows: truth, clients, E1-0.5 events), joined by run to the step-B rows
(scoring-audit-2026-11-19/stepb/rows.jsonl: per client the frozen v2-owd alarm spans and the forward GT-Q episodes;
the plan stimuli [start, end, target, ...]). Client bitrate = topology.yaml rate_kbps.

Per (client c, event e), e's window = [t0, close]:
  S(c, e) = some plan stimulus whose target truth set holds c overlaps [t0, close] (FLAG: the stimulus list of the
            step-B row; targets matched to the run's truth sets by name);
  Q(c, e) = some forward GT-Q episode of c overlaps [t0, close];
  x(c, e) = 1 if c is in the 1s, NA if in e's NA, else 0.
(a) Rates, two versions:
    plan:     hot = the event's 'hot' truth sets hold c (as het_rates.py); cold = otherwise.
    combined: hot = S and Q (class 1); cold = neither (class 2); S-only (class 3) and Q-only (class 4) events are
              left out of both rates and counted.
    miss = hot, observed, x = 0 / hot, observed; false alarm = cold, observed, x = 1 / cold, observed.
(b) Every plan miss (hot, observed, x = 0) split by c's alarm spans and its episode = the plan stimulus windows of c
    that contain t0 (merged; FLAG: [start, end] of those windows):
    (i) late: an alarm span of c starts in (close, episode end]; lateness = that start - t0;
    (ii) already on: a span of c covers t0 (started before t0) but c is not NA 'in-alarm';
    (iii) none: no span of c intersects the episode.
    Plus "other": the event has no stimulus window of c containing t0 (hot by the 'hot' list only).
(c) Second matrix (the frozen event rule is unchanged): x2(c, e) = 1 if x = 1, or if c has an alarm span
    intersecting e's episode (c's plan stimulus windows containing t0), including NA 'in-alarm' clients; other NA stay
    NA; events with no episode for c keep x. Rates of x2 under the plan state; pool for test d = x2 with the
    combined state (het-rates-m2.json).
Pools (as het_rates.py): clients with >= 10 observed hot and >= 10 observed cold events.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "reports"))
from runpath import run_dir  # noqa: E402

MIN_EV = 10


def ovl(iv, a, b):
    return any(s < b and e > a for s, e in iv)


def merge(iv):
    out = []
    for s, e in sorted(iv):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


def stepb_index():
    idx = {}
    with (ROOT / "reports" / "scoring-audit-2026-11-19" / "stepb" / "rows.jsonl").open() as fh:
        for x in fh:
            n = x[9:x.find('"', 9)]
            idx[n] = x
    return idx


def rate(c):
    def r(h, k):
        return k / h if h else None
    return r


def main():
    sb = stepb_index()
    counters = defaultdict(lambda: defaultdict(float))     # (version, client key) -> counts
    per = {}                                               # client key -> attributes
    split = defaultdict(lambda: defaultdict(int))          # (rate, aqm) -> class -> n
    late = defaultdict(list)                               # (rate) -> lateness
    late_aqm = defaultdict(list)
    for x in (ROOT / "reports" / "npr-step0b-2026-11-17" / "rows.jsonl").read_text().splitlines():
        if not x.strip():
            continue
        r = json.loads(x)
        if "error" in r or not r["truth"] or r["run"] not in sb:
            continue
        b = json.loads(sb[r["run"]])
        truth = r["truth"]
        leaf = {c: n for n, v in truth.items() if v["level"] == "leaf" for c in v["members"]}
        try:
            topo = yaml.safe_load((run_dir(r["campaign"], r["run"]) / "topology.yaml").read_text())
            rk = {s: v.get("rate_kbps") for s, v in topo["subscribers"].items()}
        except Exception:  # noqa: BLE001
            rk = {}
        stims = defaultdict(list)                          # client -> stimulus windows
        for st in b.get("stimuli", []):
            s0, s1, tgt = st[0], st[1], st[2]
            if tgt in truth:
                for c in truth[tgt]["members"]:
                    stims[c].append((s0, s1))
        aqm = r.get("aqm")
        for c in r["clients"]:
            if c not in leaf:
                continue
            f = b["flows"].get(c, {})
            spans = f.get("spans", [])
            gq = [(g["t0"], g["t1"]) for g in f.get("gtq", []) if g.get("dir", "forward") == "forward"]
            key = (r["run"], c)
            per[key] = {"run": r["run"], "client": c, "rate_kbps": rk.get(c), "aqm": aqm}
            C = counters
            for e in r["cands"]["E1-0.5"]:
                t0, t1 = e["t0"], e["close"]
                na = c in e["na"]
                inal = e["na"].get(c) == "in-alarm"
                x1 = c in e["ones"]
                plan_hot = any(c in truth[n]["members"] for n in e.get("hot", []) if n in truth)
                S = ovl(stims[c], t0, t1)
                Q = ovl(gq, t0, t1)
                ep = merge([w for w in stims[c] if w[0] <= t0 <= w[1]])
                ep_on = bool(ep) and ovl(spans, ep[0][0], ep[-1][1])
                # second matrix
                if ep and (x1 or ep_on) and (not na or inal):
                    x2, na2 = True, False
                else:
                    x2, na2 = x1, na
                for ver, hot, cold, xx, nn in (("plan", plan_hot, not plan_hot, x1, na),
                                               ("comb", S and Q, (not S) and (not Q), x1, na),
                                               ("m2-plan", plan_hot, not plan_hot, x2, na2),
                                               ("m2-comb", S and Q, (not S) and (not Q), x2, na2)):
                    d = C[(ver, key)]
                    d["n"] += 1
                    if nn:
                        d["na"] += 1
                        continue
                    if hot:
                        d["h"] += 1
                        d["hm"] += not xx
                    elif cold:
                        d["co"] += 1
                        d["cf"] += xx
                    else:
                        d["cls3" if S else "cls4"] += 1
                # (b) split of plan misses
                if plan_hot and not na and not x1:
                    rkey = (rk.get(c), aqm)
                    if not ep:
                        split[rkey]["other"] += 1
                        continue
                    starts = [s for s, _ in spans if t1 < s <= ep[-1][1]]
                    if any(s < t0 <= e_ for s, e_ in spans):
                        split[rkey]["ii already on"] += 1
                    elif starts:
                        split[rkey]["i late"] += 1
                        late[rk.get(c)].append(min(starts) - t0)
                        late_aqm[aqm].append(min(starts) - t0)
                    elif not ovl(spans, ep[0][0], ep[-1][1]):
                        split[rkey]["iii none"] += 1
                    else:
                        split[rkey]["iv span ends before t0 / other"] += 1
    L = ["# Client heterogeneity: rates under plan / combined state, miss split, second matrix (2026-11-22)\n",
         __doc__.split("\n\n", 2)[2].strip() + "\n"]

    def pool(ver):
        P = []
        for key, a in per.items():
            d = counters[(ver, key)]
            if d["h"] >= MIN_EV and d["co"] >= MIN_EV:
                P.append({**a, "m": d["hm"] / d["h"], "f": d["cf"] / d["co"], "na": d["na"] / d["n"],
                          "hot": d["h"], "cold": d["co"]})
        return P

    q = lambda v: " / ".join(f"{np.percentile(v, p):.3f}" for p in (50, 90)) + f" / {max(v):.3f}" if v else "-"  # noqa: E731
    L.append("## (a) + (c) Per-client rates by bitrate (pool: >= 10 observed hot and cold events)\n")
    L.append("| version | bitrate kb/s | clients in pool | miss p50 / p90 / max | mean miss | false alarm p50 / p90 / max | "
             "mean false alarm | events left out (S-only / Q-only), all clients |")
    L.append("|---" * 8 + "|")
    for ver in ("plan", "comb", "m2-plan", "m2-comb"):
        P = pool(ver)
        name = {"plan": "plan (as test d)", "comb": "combined (S and Q / neither)", "m2-plan": "matrix 2, plan state",
                "m2-comb": "matrix 2, combined state"}[ver]
        c3 = sum(counters[(ver, k)]["cls3"] for k in per)
        c4 = sum(counters[(ver, k)]["cls4"] for k in per)
        by = defaultdict(list)
        for d in P:
            by[d["rate_kbps"]].append(d)
        for k in sorted(by, key=lambda z: (z is None, z)) + ["all"]:
            v = P if k == "all" else by[k]
            L.append(f"| {name} | {k} | {len(v)} | {q([d['m'] for d in v])} | {np.mean([d['m'] for d in v]):.3f} | "
                     f"{q([d['f'] for d in v])} | {np.mean([d['f'] for d in v]):.3f} | "
                     + (f"{c3:.0f} / {c4:.0f}" if k == "all" else "") + " |")
        (HERE / f"het-rates-{ver}.json").write_text(json.dumps(P))
    L.append("")
    L.append("## (b) Plan misses split by the client's own alarm spans, per bitrate and AQM\n")
    cls = ("i late", "ii already on", "iii none", "iv span ends before t0 / other", "other")
    L.append("| bitrate kb/s | AQM | misses | " + " | ".join(cls) + " |")
    L.append("|---" * (3 + len(cls)) + "|")
    for (rk_, aqm) in sorted(split, key=lambda z: (str(z[0]), str(z[1]))):
        d = split[(rk_, aqm)]
        n = sum(d.values())
        L.append(f"| {rk_} | {aqm} | {n} | " + " | ".join(f"{d[k]} ({d[k] / n:.2f})" for k in cls) + " |")
    L.append("")
    tot = defaultdict(lambda: defaultdict(int))
    for (rk_, aqm), d in split.items():
        for k, v in d.items():
            tot[rk_][k] += v
    L.append("Per bitrate, all AQMs:\n")
    L.append("| bitrate kb/s | misses | " + " | ".join(cls) + " | lateness of (i) p50 / p90 / max s |")
    L.append("|---" * (3 + len(cls)) + "|")
    for rk_ in sorted(tot, key=lambda z: (z is None, z)):
        d = tot[rk_]
        n = sum(d.values())
        lt = late.get(rk_, [])
        L.append(f"| {rk_} | {n} | " + " | ".join(f"{d[k]} ({d[k] / n:.2f})" for k in cls) + " | "
                 + (f"{np.percentile(lt, 50):.2f} / {np.percentile(lt, 90):.2f} / {max(lt):.2f}" if lt else "-") + " |")
    L.append("")
    L.append("Lateness of (i) per AQM (p50 / p90 s, n): " + "; ".join(
        f"{a}: {np.percentile(v, 50):.2f} / {np.percentile(v, 90):.2f} (n {len(v)})" for a, v in sorted(late_aqm.items(), key=str)) + "\n")
    (HERE / "het2.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Delay matrix diagnostics on the 77 multi-leaf development runs (user 2026-11-22, items 2 and 3; PROVISIONAL
settings). Reads dm-feat2.jsonl, dm-readers-rows.jsonl and the npr-step0b rows; read-only.

    dm_diag.py run [--jobs N]   -> dm-diag-rows.jsonl (per run: per leaf first output read per reader and setting)
    dm_diag.py report           -> dm-diag.md

Item 2: runs in which a reader outputs no correct leaf (first-correct rule of nprc_emu.py (c)), per setting, with AQM,
topology, block; per true leaf: events in which it is hot (plan, scoring only), share of its members marked 1 / 0 / NA
in those events, events in which it is the only hot leaf, and whether every one of its hot events also has another
leaf hot ("always together").
Item 3: events with two or more leaves hot. Alarming leaves are ranked by their number of alarming clients in the
event (larger / smaller; ties apart); per rank the share of members marked 0 / 1 / NA; and per true leaf the first read
at which the leaf is output as a group (NPR-B, NPR-C provisional, NPR-C confirmed), on the alarm matrix and D1-D3.
"""
import json
import sys
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path[:0] = [str(HERE), str(HERE.parent)]
import dm_eval as E  # noqa: E402  (FEAT / out: the matrix input, DM_INPUT)
SETS = ("alarm", "D1", "D2", "D3")


def part(args):
    line, jline = args
    import dm_eval as E
    import npr_b_incr as I
    import nprc
    import step12
    r = json.loads(line)
    j = json.loads(jline)
    clients = list(r["clients"])
    leaves = {n: frozenset(v["members"]) for n, v in r["truth"].items() if v["level"] == "leaf" and len(v["members"]) >= 2}
    out = {"run": r["run"], "first": {}}
    for st in SETS:
        ev = r["cands"]["E1-0.5"] if st == "alarm" else E.dm_events(r, j, st)
        rb, rc = I.ReaderBIncr(clients), nprc.Reader(clients)
        lf = defaultdict(dict)
        for i, e in enumerate(ev, 1):
            col = step12.matrix_col(e, clients)
            rb.add(col)
            rc.add(col)
            G = {"NPR-B": {frozenset(g) for g in rb.read((0.05,))["groups"][0.05]},
                 "NPR-C conf": {frozenset(g) for g in rc.read()["groups"][0.05]},
                 "NPR-C prov": {frozenset(g) for g in rc.provisional()}}
            for nm, gs in G.items():
                for n, m in leaves.items():
                    if n not in lf[nm] and m in gs:
                        lf[nm][n] = i
        out["first"][st] = lf
    return out


def run(jobs):
    import nprc_emu as NE
    F = {json.loads(x)["run"]: x for x in E.FEAT.read_text().splitlines() if x.strip()}
    todo = [(x, F[json.loads(x)["run"]]) for x in NE.in_scope_multi() if json.loads(x)["run"] in F]
    with Pool(jobs) as p, E.out("dm-diag-rows.jsonl").open("w") as fh:
        for res in p.imap_unordered(part, todo):
            fh.write(json.dumps(res) + "\n")
            fh.flush()


def report():
    import dm_eval as E
    import nprc_emu as NE
    F = E.load_feat()
    rows = {json.loads(x)["run"]: json.loads(x) for x in NE.in_scope_multi()}
    RR = [json.loads(x) for x in E.out("dm-readers-rows.jsonl").read_text().splitlines() if x.strip()]
    M = {(r["run"], r["setting"]): r for r in RR if r.get("kind") == "M"}
    D = {}
    if E.out("dm-diag-rows.jsonl").exists():
        D = {json.loads(x)["run"]: json.loads(x) for x in E.out("dm-diag-rows.jsonl").read_text().splitlines()}
    L = ["# Delay matrix diagnostics: runs without a correct leaf; several-leaves-hot events (2026-11-22, PROVISIONAL)\n",
         __doc__.split("\n\n", 2)[2].strip() + "\n"]

    def leafstats(run, st):
        r, j = rows[run], F.get(run)
        tr = r["truth"]
        leaves = {n: set(v["members"]) for n, v in tr.items() if v["level"] == "leaf"}
        ev = r["cands"]["E1-0.5"]
        feats = {e["i"]: e for e in j["events"]} if j else {}
        S = {}
        for n, mem in leaves.items():
            hot_ev = [i for i, e in enumerate(ev) if any(n == h or (h in tr and mem <= set(tr[h]["members"]))
                                                         for h in e.get("hot", []))]
            only = [i for i in hot_ev if [h for h in ev[i].get("hot", []) if h in tr and tr[h]["level"] == "leaf"] == [n]]
            marks = Counter()
            for i in hot_ev:
                for c in mem:
                    fc = feats.get(i, {}).get("c", {}).get(c)
                    if fc is None:
                        continue
                    m = fc["x"] if st == "alarm" else E.mark(fc, E.SETTINGS[st])
                    marks["NA" if m is None else m] += 1
            tot = sum(marks.values()) or 1
            S[n] = (len(mem), len(hot_ev), len(only), marks[1] / tot, marks[0] / tot, marks["NA"] / tot)
        return S

    L.append("## Item 2. Runs without a correct leaf, per reader and setting\n")
    for nm, key in (("NPR-B", "NPR-B"), ("NPR-C confirmed", "NPR-C"), ("NPR-A", "NPR-A")):
        L.append(f"### {nm}\n")
        L.append("| setting | runs | run (AQM, topology, block): per leaf size / hot events / only-hot events / "
                 "members marked 1 / 0 / NA in its hot events |")
        L.append("|---|---|---|")
        for st in SETS:
            bad = [run for run in rows if (run, st) in M and not (M[(run, st)]["first"].get(key) or [None])[0]]
            cells = []
            for run in sorted(bad):
                r = rows[run]
                ls = leafstats(run, st)
                cells.append(f"**{run}** ({r.get('aqm')}, {r.get('topology')}, {r.get('block')}): " + "; ".join(
                    f"{n} {a} / {b} / {c} / {d:.2f} / {e:.2f} / {f:.2f}" for n, (a, b, c, d, e, f) in sorted(ls.items())))
            L.append(f"| {st} | {len(bad)} | " + "<br>".join(cells) + " |")
        L.append("")
    # item 3
    L.append("## Item 3. Events with two or more leaves hot: members by alarming-leaf rank (non-FQ AQMs)\n")
    L.append("Rank by the number of alarming clients of the leaf in the event. Cell = share of members marked 0 / 1 / NA (n).\n")
    agg = defaultdict(lambda: defaultdict(Counter))
    loser = defaultdict(Counter)       # (setting) -> leaf rank that loses (more 0s)
    for run, r in rows.items():
        if r.get("aqm") in ("fq_codel", "cake") or run not in F:
            continue
        tr = r["truth"]
        leaf = {c: n for n, v in tr.items() if v["level"] == "leaf" for c in v["members"]}
        ev = r["cands"]["E1-0.5"]
        for e in F[run]["events"]:
            E1 = ev[e["i"]]
            hl = [h for h in E1.get("hot", []) if h in tr and tr[h]["level"] == "leaf"]
            if len(hl) < 2 or any(h in tr and tr[h]["level"] != "leaf" for h in E1.get("hot", [])):
                continue
            na = Counter(leaf.get(o) for o in E1["ones"])
            ranked = sorted(hl, key=lambda n: -na.get(n, 0))
            rank = {}
            for k, n in enumerate(ranked):
                if na.get(n, 0) == 0:
                    rank[n] = "hot, no alarming client"
                elif k == 0 and (len(ranked) < 2 or na.get(ranked[1], 0) < na[n]):
                    rank[n] = "larger alarming leaf"
                elif k == 0 or na.get(ranked[k - 1], 0) == na[n] and k == 1 and na.get(ranked[0], 0) == na[n]:
                    rank[n] = "tie"
                else:
                    rank[n] = "smaller alarming leaf"
            for st in SETS:
                zero = {}
                for c, fc in e["c"].items():
                    n = leaf.get(c)
                    if n not in rank:
                        continue
                    m = fc["x"] if st == "alarm" else E.mark(fc, E.SETTINGS[st])
                    agg[st][rank[n]]["NA" if m is None else m] += 1
                    zero.setdefault(n, []).append(m == 0)
                al = [n for n in rank if rank[n] in ("larger alarming leaf", "smaller alarming leaf")]
                if len(al) >= 2:
                    worst = max(al, key=lambda n: np.mean(zero.get(n, [0])))
                    if np.mean(zero.get(worst, [0])) > 0:
                        loser[st][rank[worst]] += 1
    L.append("| rank | " + " | ".join(SETS) + " |")
    L.append("|---" * (1 + len(SETS)) + "|")
    for rk in ("larger alarming leaf", "smaller alarming leaf", "tie", "hot, no alarming client"):
        cells = []
        for st in SETS:
            c = agg[st][rk]
            n = sum(c.values())
            cells.append(f"{c[0] / n:.2f} / {c[1] / n:.2f} / {c['NA'] / n:.2f} (n {n})" if n else "-")
        L.append(f"| {rk} | " + " | ".join(cells) + " |")
    L.append("")
    L.append("Events (with two alarming leaves) in which some members are marked 0, by the rank of the leaf with the "
             "larger share of 0s: " + "; ".join(f"{st}: {dict(loser[st])}" for st in SETS) + "\n")
    if D:
        L.append("### First read at which each true leaf is output (leaves that are hot together with another leaf "
                 "in >= 1 event; p50 / p90 events; never output in brackets)\n")
        L.append("| reader | " + " | ".join(SETS) + " |")
        L.append("|---" * (1 + len(SETS)) + "|")
        for nm in ("NPR-B", "NPR-C prov", "NPR-C conf"):
            cells = []
            for st in SETS:
                v, never = [], 0
                for run, d in D.items():
                    r = rows[run]
                    tr = r["truth"]
                    for n, vv in tr.items():
                        if vv["level"] != "leaf" or len(vv["members"]) < 2:
                            continue
                        together = any(n in e.get("hot", []) and sum(1 for h in e.get("hot", []) if h in tr and
                                                                     tr[h]["level"] == "leaf") >= 2
                                       for e in r["cands"]["E1-0.5"])
                        if not together:
                            continue
                        f = d["first"][st].get(nm, {}).get(n)
                        if f is None:
                            never += 1
                        else:
                            v.append(f)
                cells.append(f"{np.percentile(v, 50):.0f} / {np.percentile(v, 90):.0f} ({never})" if v else "-")
            L.append(f"| {nm} | " + " | ".join(cells) + " |")
        L.append("")
    E.out("dm-diag.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:40]))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["run"]:
        run(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)
        report()
    else:
        report()

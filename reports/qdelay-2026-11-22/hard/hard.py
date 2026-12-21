#!/usr/bin/env python3
"""Harder cases for the qdelay measurement (user 2026-11-22, items a, b, d; item e dropped by the user).
Same measurement as ../qdelay.py (functions imported, not copied): per-client 33 ms send-time ticks of
OWD - causal running min, group component = min / q25 / median over the reference group's other members, slope and
smallest residual over [start, end + 0.5 s], "clearly up" against [start - 2 s, start].

    hard.py measure [--runs R1,..] [--jobs 2]     -> rows.jsonl + measure.log (append, per run; resumable)
    hard.py report                                -> tables.md

Only runs with more than one plan egress (multi-leaf or shared upstream) are measured. Rows (FLAG):
  kind "leaf": a leaf episode (plan stimuli on that leaf, merged, as qdelay.py E3), reference = that leaf.
     Members: cls 1 / 2 / NA / 4 as qdelay.py C1. Every other client with an egress: role "other",
     state "calm" (qdelay class 3 rule) or "busy" (some non-access stimulus on an egress containing it, or an access
     stimulus on it, intersects [start - 2 s, end + 1 s]); busy_leaf = its own leaf has such a stimulus;
     busy_inner = an inner egress containing it has one; rel "sib" = shares an inner plan egress with the reference
     leaf, else "other". Episode tags: ov_leaves = other leaves with an episode intersecting [start, end + 0.5 s];
     ov_inner = an inner egress containing the leaf has a stimulus intersecting [start - 2 s, end + 1 s].
  kind "inner": an inner-egress episode; for every member c two kinds of rows: ref = the inner egress (leave-one-out)
     and ref = each child leaf L inside it (leave-one-out if c in L; same_child flag). ov_child = child leaves with a
     stimulus intersecting [start - 2 s, end + 1 s].
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

sys.dont_write_bytecode = True
os.environ.setdefault("OMP_NUM_THREADS", "1")

import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import qdelay as Q  # noqa: E402  (read-only import of the item-5 functions)
import det_eval  # noqa: E402
from runpath import run_dir  # noqa: E402

ROWS = HERE / os.environ.get("HARD_ROWS", "rows.jsonl")
LOG = HERE / os.environ.get("HARD_LOG", "measure.log")


def score(T, own_c, others, a, b, nt):
    pre_sl = slice(max(0, int(math.floor((a - Q.PRE) / Q.TICK))), int(math.floor(a / Q.TICK)))
    win_sl = slice(int(math.floor(a / Q.TICK)), min(nt, int(math.ceil((b + Q.POST) / Q.TICK))))
    sl = slice(pre_sl.start, win_sl.stop)
    M = np.array([T[o]["send"][sl] for o in others])
    own = T[own_c]["send"][sl]
    ps = slice(0, pre_sl.stop - pre_sl.start)
    ws = slice(ps.stop, sl.stop - sl.start)
    out = {}
    for v in Q.VERS:
        G = Q.group_comp(M, Q.QS[v])
        if G is None:
            continue
        for k, x in Q.measure_one(own, G, ps, ws).items():
            out[f"{k}_{v}"] = x
    return out


def worker(name):
    t0 = time.time()
    S, R = META
    s, r = S[name], R[name]
    rd = run_dir(r["campaign"], name)
    plan = json.loads((rd / "v3-plan.json").read_text())
    if len(plan["egress"]) < 2:
        return name, [], time.time() - t0
    run = det_eval.Run(rd)
    nt = int(math.ceil(run.duration / Q.TICK)) + 2
    egress0 = {k: list(v["clients"]) for k, v in plan["egress"].items()}
    T = {}
    for c in sorted({c for v in egress0.values() for c in v}):
        x = Q.client_ticks(run, c, nt)
        if x is not None:
            T[c] = x
    egress = {k: [c for c in v if c in T] for k, v in egress0.items()}
    leafs = {k for k, v in egress.items() if not any(set(w) < set(v) for kk, w in egress.items() if kk != k and w)}
    inners = set(egress) - leafs
    gstim, astim = defaultdict(list), defaultdict(list)
    for t in s["stimuli"]:
        if t.get("status") != "in":
            continue
        if t["kind"] in ("access", "loss"):
            astim[t["target"]].append((float(t["start"]), float(t["end"])))
        elif t["target"] in egress:
            gstim[t["target"]].append((float(t["start"]), float(t["end"])))
    c_egr = defaultdict(list)
    for k, v in egress.items():
        for c in v:
            c_egr[c].append(k)
    eps = {g: Q.merge(iv) for g, iv in gstim.items()}
    ev = r["cands"]["E1-0.5"]
    rate = {k: v.get("rate_kbps") for k, v in run.topology["subscribers"].items()}
    base0 = dict(run=name, aqm=r["aqm"], topology=s["topology"], block=r["block"])
    out = []

    def alarm_sets(a, b):
        ones, nas = set(), set()
        for e in ev:
            if a <= e["t0"] <= b + Q.ALARM_POST:
                ones |= set(e["ones"])
                nas |= set(e["na"])
        return ones, nas

    def mcls(c, a, b, ones, nas):
        if Q.inter(a - Q.CALM_PRE, b + Q.CALM_POST, astim.get(c, [])):
            return "4"
        return "1" if c in ones else ("NA" if c in nas else "2")

    for g in sorted(eps):
        mem = egress[g]
        if len(mem) < 2:
            continue
        for k_ep, (a, b) in enumerate(eps[g]):
            lo, hi = a - Q.CALM_PRE, b + Q.CALM_POST
            ones, nas = alarm_sets(a, b)
            if g in leafs:
                ov_leaves = sorted(h for h in leafs if h != g and any(x < b + Q.POST and y > a for x, y in eps.get(h, [])))
                ov_inner = sorted(h for h in inners if set(mem) <= set(egress[h]) and Q.inter(lo, hi, gstim.get(h, [])))
                base = dict(base0, kind="leaf", group=g, ref=g, size=len(mem), ep=k_ep, start=a, end=b,
                            ov_leaves=ov_leaves, ov_inner=ov_inner)
                for c in mem:
                    out.append(dict(base, client=c, role="member", cls=mcls(c, a, b, ones, nas), rate_kbps=rate.get(c),
                                    alarmed=c in ones, **score(T, c, [o for o in mem if o != c], a, b, nt)))
                for c in T:
                    if c in mem or not c_egr[c]:
                        continue
                    busy_by = sorted(k for k in c_egr[c] if Q.inter(lo, hi, gstim.get(k, [])))
                    acc = Q.inter(lo, hi, astim.get(c, []))
                    own_leaf = [k for k in c_egr[c] if k in leafs]
                    sib = any(set(mem) <= set(egress[h]) and c in egress[h] for h in inners)
                    out.append(dict(base, client=c, role="other", cls="3" if not busy_by and not acc else "3busy",
                                    state="calm" if not busy_by and not acc else "busy", busy_by=busy_by, access=acc,
                                    busy_leaf=any(k in leafs for k in busy_by), busy_inner=any(k in inners for k in busy_by),
                                    own_leaf=own_leaf[0] if own_leaf else None, rel="sib" if sib else "other",
                                    rate_kbps=rate.get(c), alarmed=c in ones, **score(T, c, list(mem), a, b, nt)))
            else:
                children = sorted(h for h in leafs if set(egress[h]) <= set(mem) and len(egress[h]) >= 2)
                ov_child = sorted(h for h in children if Q.inter(lo, hi, gstim.get(h, [])))
                base = dict(base0, kind="inner", group=g, size=len(mem), ep=k_ep, start=a, end=b, children=children,
                            ov_child=ov_child)
                for c in mem:
                    cl = mcls(c, a, b, ones, nas)
                    my = [h for h in children if c in egress[h]]
                    out.append(dict(base, client=c, ref=g, ref_kind="inner", cls=cl, rate_kbps=rate.get(c),
                                    own_leaf=my[0] if my else None, alarmed=c in ones,
                                    **score(T, c, [o for o in mem if o != c], a, b, nt)))
                    for h in children:
                        oth = [o for o in egress[h] if o != c]
                        out.append(dict(base, client=c, ref=h, ref_kind="child", same_child=c in egress[h], cls=cl,
                                        rate_kbps=rate.get(c), own_leaf=my[0] if my else None, alarmed=c in ones,
                                        **score(T, c, oth, a, b, nt)))
    return name, out, time.time() - t0


def init(meta):
    global META
    META = meta


def done_runs():
    if not LOG.exists():
        return set()
    log = {m.group(1): int(m.group(2)) for m in re.finditer(r"^(\S+) rows=(\d+)", LOG.read_text(), re.M)}
    c = defaultdict(int)
    if ROWS.exists():
        for x in ROWS.open():
            try:
                c[json.loads(x)["run"]] += 1
            except json.JSONDecodeError:
                pass
    return {k for k, v in log.items() if c.get(k, 0) == v}


def cmd_measure(a):
    S, R = Q.load_meta()
    names = [n for n in R if n in S and S[n]["status"] == "in"]
    if a.runs:
        names = a.runs.split(",")
    done = done_runs()
    names = [n for n in names if n not in done]
    names.sort(key=lambda n: Q.AQM_ORDER.get(R[n]["aqm"], 2))
    t = time.time()
    with LOG.open("a") as lg:
        lg.write(f"start {time.strftime('%H:%M:%S')} todo {len(names)} skip {len(done)} jobs {a.jobs}\n")
        lg.flush()
        with ROWS.open("a") as fh, Pool(min(a.jobs, 2), initializer=init, initargs=((S, R),)) as P:
            for name, rows, dt in P.imap(worker, names):
                for x in rows:
                    fh.write(json.dumps(x) + "\n")
                fh.flush()
                lg.write(f"{name} rows={len(rows)} {dt:.1f}s\n")
                lg.flush()
        lg.write(f"done {len(names)} runs wall {time.time() - t:.1f}s {time.strftime('%H:%M:%S')}\n")


# ── report ───────────────────────────────────────────────────────────────

FQ = ("fq_codel", "cake")


def dist_rows(L, label, sub, vers=("med",)):
    for v in vers:
        ps, n = Q.pct([x.get(f"slope_{v}") for x in sub])
        pr, m = Q.pct([x.get(f"minres_{v}") for x in sub])
        orr = Q.pct([x.get(f"own_rise_{v}") for x in sub])[0].split(" / ")
        gr = Q.pct([x.get(f"g_rise_{v}") for x in sub])[0].split(" / ")
        L.append(f"| {label} | {v} | {n} | {ps} | {m} | {pr} | {orr[1] if len(orr) > 1 else '–'} | "
                 f"{gr[1] if len(gr) > 1 else '–'} |")


HDR = ("| set | version | n slope | slope p10/p50/p90 | n minres | smallest residual ms p10/p50/p90 | own rise ms p50 | "
       "group rise ms p50 |\n|---|---|---|---|---|---|---|---|")


def aucs(pos, neg, v="med"):
    return (Q.fa(Q.auc([x.get(f"slope_{v}") for x in pos], [x.get(f"slope_{v}") for x in neg])),
            Q.fa(Q.auc([x.get(f"minres_{v}") for x in pos], [x.get(f"minres_{v}") for x in neg])))


def cmd_report(a):
    ok = done_runs()
    rows = [json.loads(x) for x in ROWS.open()]
    rows = [x for x in rows if x["run"] in ok]
    L = [f"rows {len(rows)}; runs measured with rows {len({x['run'] for x in rows})}; complete runs {len(ok)}\n"]
    leaf = [x for x in rows if x["kind"] == "leaf"]
    for x in leaf:
        x["fq"] = "FQ" if x["aqm"] in FQ else ("mixab" if x["aqm"] == "mixab" else "non-FQ")
    # a
    L.append("## a. Leaf episodes overlapping an episode of another leaf (separate stimuli, different targets)\n")
    L.append("Overlap = ov_leaves non-empty; 'alone' = no other-leaf episode and no inner stimulus (ov_inner empty).\n")
    for fq in ("non-FQ", "FQ", "mixab"):
        L.append(f"### a1. Class distributions, {fq} (FQ = fq_codel/cake)\n")
        L.append(HDR)
        for lab, cond in (("overlap", lambda x: x["ov_leaves"] and not x["ov_inner"]),
                          ("alone", lambda x: not x["ov_leaves"] and not x["ov_inner"])):
            sub = [x for x in leaf if x["fq"] == fq and cond(x)]
            for c, f in (("1 member alarmed", lambda x: x["role"] == "member" and x["cls"] == "1"),
                         ("2 member no alarm", lambda x: x["role"] == "member" and x["cls"] == "2"),
                         ("3 non-member calm", lambda x: x["role"] == "other" and x["state"] == "calm"),
                         ("3busy member of overlapping leaf B", lambda x: x["role"] == "other" and x["own_leaf"] in x["ov_leaves"]),
                         ("3busy other", lambda x: x["role"] == "other" and x["state"] == "busy" and x["own_leaf"] not in x["ov_leaves"])):
                ss = [x for x in sub if f(x)]
                if ss:
                    dist_rows(L, f"{lab}: {c}", ss, vers=Q.VERS)
        L.append("")
    L.append("### a2. Separation during overlap (slope / smallest residual against A's group component, median version)\n")
    L.append("| aqm | n A members (1+2) | n B members (overlapping leaf) | n calm non-members | AUC slope A vs B | "
             "AUC minres A vs B | AUC slope A vs calm | AUC slope A-class2 vs B | AUC slope A vs B (min version) |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    by = defaultdict(list)
    for x in leaf:
        if x["ov_leaves"] and not x["ov_inner"]:
            by[x["aqm"]].append(x)
            by["all " + x["fq"]].append(x)
    for k in sorted(by):
        g = by[k]
        A = [x for x in g if x["role"] == "member" and x["cls"] in ("1", "2")]
        A2 = [x for x in A if x["cls"] == "2"]
        B = [x for x in g if x["role"] == "other" and x["own_leaf"] in x["ov_leaves"]]
        C = [x for x in g if x["role"] == "other" and x["state"] == "calm"]
        s1, m1 = aucs(A, B)
        L.append(f"| {k} | {len(A)} | {len(B)} | {len(C)} | {s1} | {m1} | {aucs(A, C)[0]} | {aucs(A2, B)[0]} | "
                 f"{aucs(A, B, 'min')[0]} |")
    L.append("")
    # how much of B's window overlaps
    L.append("### a3. Overlap episodes: count and B rows by own alarm\n")
    L.append("| aqm | overlap episodes | B rows alarmed | B slope p50 alarmed | B rows not alarmed | B slope p50 not alarmed |")
    L.append("|---|---|---|---|---|---|")
    for k in sorted(by):
        g = by[k]
        neps = len({(x["run"], x["group"], x["ep"]) for x in g})
        B = [x for x in g if x["role"] == "other" and x["own_leaf"] in x["ov_leaves"]]
        Ba = [x for x in B if x["alarmed"]]
        Bn = [x for x in B if not x["alarmed"]]
        L.append(f"| {k} | {neps} | {len(Ba)} | {Q.pct([x.get('slope_med') for x in Ba])[0].split(' / ')[1] if Ba else '–'} | "
                 f"{len(Bn)} | {Q.pct([x.get('slope_med') for x in Bn])[0].split(' / ')[1] if Bn else '–'} |")
    L.append("")
    # b(i)
    inner = [x for x in rows if x["kind"] == "inner"]
    L.append("## b(i). Inner (shared upstream) egress episodes\n")
    L.append("Rows per member: vs the inner group's component (leave-one-out) and vs each child leaf's component "
             "(leave-one-out if own child). 'clean' = no child-leaf stimulus intersecting [start - 2 s, end + 1 s].\n")
    for fq in (False, True):
        L.append(f"### b1. {'fq_codel/cake' if fq else 'non-FQ'}\n")
        L.append(HDR)
        for lab, cond in (("clean", lambda x: not x["ov_child"]), ("child stimulus too", lambda x: bool(x["ov_child"]))):
            sub = [x for x in inner if (x["aqm"] in FQ) == fq and cond(x)]
            for c, f in (("vs inner, alarmed", lambda x: x["ref_kind"] == "inner" and x["cls"] == "1"),
                         ("vs inner, no alarm", lambda x: x["ref_kind"] == "inner" and x["cls"] == "2"),
                         ("vs own child leaf", lambda x: x["ref_kind"] == "child" and x["same_child"] and x["cls"] in ("1", "2")),
                         ("vs sibling child leaf", lambda x: x["ref_kind"] == "child" and not x["same_child"] and x["cls"] in ("1", "2"))):
                ss = [x for x in sub if f(x)]
                if ss:
                    dist_rows(L, f"{lab}: {c}", ss, vers=Q.VERS)
        L.append("")
    L.append("### b2. Inner episodes, clean: can the child-leaf component tell own child from sibling child? (median version)\n")
    L.append("| aqm | n own-child rows | n sibling-child rows | AUC slope own vs sibling | AUC minres own vs sibling | "
             "slope p50 own | slope p50 sibling |")
    L.append("|---|---|---|---|---|---|---|")
    by = defaultdict(list)
    for x in inner:
        if x["ref_kind"] == "child" and not x["ov_child"] and x["cls"] in ("1", "2"):
            by[x["aqm"]].append(x)
    for k in sorted(by):
        own = [x for x in by[k] if x["same_child"]]
        sib = [x for x in by[k] if not x["same_child"]]
        s1, m1 = aucs(own, sib)
        L.append(f"| {k} | {len(own)} | {len(sib)} | {s1} | {m1} | "
                 f"{Q.pct([x.get('slope_med') for x in own])[0].split(' / ')[1]} | "
                 f"{Q.pct([x.get('slope_med') for x in sib])[0].split(' / ')[1]} |")
    L.append("")
    # b(ii)
    L.append("## b(ii). Leaf-only episodes (no other-leaf episode, no inner stimulus): calm clients sharing the upstream "
             "(sib) vs calm clients not sharing a shaped upstream egress (other)\n")
    L.append("| aqm | topology | rel | n | slope med p10/p50/p90 | minres med p10/p50/p90 | own rise ms p50 | "
             "AUC slope members (1+2) vs these |")
    L.append("|---|---|---|---|---|---|---|---|")
    by = defaultdict(list)
    for x in leaf:
        if not x["ov_leaves"] and not x["ov_inner"]:
            by[(x["aqm"], x["topology"])].append(x)
    for k in sorted(by):
        g = by[k]
        M = [x for x in g if x["role"] == "member" and x["cls"] in ("1", "2")]
        for rel in ("sib", "other"):
            C = [x for x in g if x["role"] == "other" and x["state"] == "calm" and x["rel"] == rel]
            if not C:
                continue
            orr = Q.pct([x.get("own_rise_med") for x in C])[0].split(" / ")
            L.append(f"| {k[0]} | {k[1]} | {rel} | {len(C)} | {Q.pct([x.get('slope_med') for x in C])[0]} | "
                     f"{Q.pct([x.get('minres_med') for x in C])[0]} | {orr[1] if len(orr) > 1 else '–'} | {aucs(M, C)[0]} |")
    L.append("")
    # d mixab
    L.append("## d. mixab (M8): per leaf / reference, median version\n")
    L.append("| kind | group (ref) | AQM of the ref hop | set | n | slope p10/p50/p90 | minres p10/p50/p90 | own rise p50 | group rise p50 |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    hop_aqm = {"a": "pfifo", "b": "fq_codel", "up": "pfifo"}
    mx = [x for x in rows if x["aqm"] == "mixab"]
    for kind in ("leaf", "inner"):
        for g in sorted({x["ref"] for x in mx if x["kind"] == kind}):
            sub = [x for x in mx if x["kind"] == kind and x["ref"] == g]
            sets = (("member 1", lambda x: x.get("role") == "member" and x["cls"] == "1"),
                    ("member 2", lambda x: x.get("role") == "member" and x["cls"] == "2"),
                    ("calm non-member", lambda x: x.get("role") == "other" and x["state"] == "calm"),
                    ("busy non-member", lambda x: x.get("role") == "other" and x["state"] == "busy")) if kind == "leaf" else \
                   (("member, same child" if g != "up" else "member", lambda x: x.get("same_child", True) and x["cls"] in ("1", "2")),
                    ("member, sibling child", lambda x: x.get("same_child") is False and x["cls"] in ("1", "2")))
            for lab, f in sets:
                ss = [x for x in sub if f(x)]
                if not ss:
                    continue
                orr = Q.pct([x.get("own_rise_med") for x in ss])[0].split(" / ")
                gr = Q.pct([x.get("g_rise_med") for x in ss])[0].split(" / ")
                L.append(f"| {kind} | {g} | {hop_aqm.get(g, '?')} | {lab} | {len(ss)} | "
                         f"{Q.pct([x.get('slope_med') for x in ss])[0]} | {Q.pct([x.get('minres_med') for x in ss])[0]} | "
                         f"{orr[1] if len(orr) > 1 else '–'} | {gr[1] if len(gr) > 1 else '–'} |")
    L.append("")
    L.append("### d2. mixab leaf episodes: member AUC vs calm non-members per leaf (median version)\n")
    L.append("| leaf | n members 1+2 | n calm | AUC slope | AUC minres |")
    L.append("|---|---|---|---|---|")
    for g in ("a", "b"):
        sub = [x for x in mx if x["kind"] == "leaf" and x["group"] == g]
        M = [x for x in sub if x["role"] == "member" and x["cls"] in ("1", "2")]
        C = [x for x in sub if x["role"] == "other" and x["state"] == "calm"]
        s1, m1 = aucs(M, C)
        L.append(f"| {g} | {len(M)} | {len(C)} | {s1} | {m1} |")
    L.append("")
    L.append("### d3. mixab: per client (leaf episodes, members 1+2, median version)\n")
    L.append("| leaf | client | rate kb/s | n | slope p10/p50/p90 | share slope > 0.5 | minres p50 |")
    L.append("|---|---|---|---|---|---|---|")
    for g in ("a", "b"):
        for c in sorted({x["client"] for x in mx if x["kind"] == "leaf" and x["group"] == g and x["role"] == "member"}):
            ss = [x for x in mx if x["kind"] == "leaf" and x["group"] == g and x["client"] == c and x["role"] == "member"
                  and x["cls"] in ("1", "2")]
            sl = [x["slope_med"] for x in ss if x.get("slope_med") is not None]
            L.append(f"| {g} | {c} | {ss[0]['rate_kbps'] if ss else '–'} | {len(ss)} | {Q.pct(sl)[0]} | "
                     f"{np.mean(np.array(sl) > 0.5) if sl else float('nan'):.2f} | "
                     f"{Q.pct([x.get('minres_med') for x in ss])[0].split(' / ')[1] if ss else '–'} |")
    L.append("")
    (HERE / "tables.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


def main(argv):
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    m = sp.add_parser("measure")
    m.add_argument("--runs")
    m.add_argument("--jobs", type=int, default=2)
    sp.add_parser("report")
    a = ap.parse_args(argv)
    {"measure": cmd_measure, "report": cmd_report}[a.cmd](a)


if __name__ == "__main__":
    main(sys.argv[1:])

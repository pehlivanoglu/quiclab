#!/usr/bin/env python3
"""Three-state output what-if (user 2026-11-20; POST-HOC DEVELOPMENT, what-if columns only; frozen candidates, scores and
rules unchanged; L3-L6 and the held-out set closed). From factor/rows.jsonl (frozen-equal NPR read traces and
per-event groups; no re-run).

    threestate.py   -> threestate.md

Rule (as given): per terminal node of the NPR output tree at a read (a node whose own split test is not accepted):
log E >= +3.00 would have split it (so a terminal node never has it); log E <= -3.00 -> "one group, confirmed";
otherwise (including a node with no test: one member, no split proposal) -> "undetermined". A client's state is the
state of its smallest output group (frozen pair rule, diag.pair_loop); a client whose smallest group was split
(it sits in a one-member half, which the output does not list) is "split-determined" (claim: alone). Clients that have
not been in any event yet have no group ("absent"). Clients in undetermined groups carry no group claim: their pairs
count as unknown (P[4]), as absent clients' pairs already do.
Matching: the trace gives per test (depth, n, leaf mix, log E, accepted), the per-event row gives the groups as client
sets; a group is matched to the test with the same depth, size and leaf mix (checked: one match per group; groups
that match no test or more than one with different states are counted and treated as undetermined).
Pair P over determined clients: the frozen pair loop's smallest-group map with undetermined clients removed
(checked: with nothing removed it reproduces the frozen per-read counts). Leaf F1 over determined: for each leaf with
>= 1 determined client, the best F1 between the leaf's determined clients and a claimed group (restricted to
determined clients); mean over those leaves; reads with no determined client give no value.
"Confirmed correct" = every member of the confirmed node is in the same truth leaf (clients with no leaf, '?', make
it "mixed with no-leaf clients", counted apart).
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import factor_report as F  # noqa: E402
from factor_report import diag, gs  # noqa: E402

NPRS = ("NPR-B", "NPR-A")
LVL = 3.0
WITHHELD = ("L3", "L4", "L5", "L6")
BINS = ((1, 1), (2, 2), (3, 3), (4, 5), (6, 10), (11, 20), (21, 10 ** 6))
WEAK = (("X3 tree16", "-X3-hdepth-tree16-"), ("m8-mixab", "-M-hhier-m8-mixab-"), ("hjoin", "-hjoin-"),
        ("fq_codel cells", "-fq_codel-"))


def bin_of(i):
    return next(f"{a}" if a == b else (f"{a}-{b}" if b < 10 ** 6 else f"{a}+") for a, b in BINS if a <= i <= b)


def pairs(clients, leaf_of, claim):
    P = np.zeros(5)
    for i, a in enumerate(clients):
        for b in clients[i + 1:]:
            same = leaf_of.get(a) is not None and leaf_of.get(a) == leaf_of.get(b)
            if a not in claim or b not in claim:
                P[4] += 1
            elif claim[a] == claim[b]:
                P[0 if same else 1] += 1
            else:
                P[2 if same else 3] += 1
    return P


def read_states(r, name, i, leaves, leaf_of, stats):
    """-> client state dict, claim dict (determined clients -> group key), confirmed nodes [(members, logE)]."""
    pe = r["cands"][name]["per_event"][i]
    t = r["readers"][name]["trace"][i]
    clients = r["clients"]
    G = [frozenset(g) for g in (pe.get("groups") or [])]
    P, _, small, _ = diag.pair_loop(clients, leaves, G, set())
    if not np.allclose(P, pe["P"]):
        raise RuntimeError(f"{r['run']} {name} read {i + 1}: pair loop does not reproduce the frozen counts")

    def depth(g):
        return sum(1 for h in G if g < h)

    def mix(g):
        return dict(Counter(leaf_of.get(c, "?") for c in g))
    node = {}
    for g in G:
        m = [s for s in t["tests"] if s["depth"] == depth(g) and s["n"] == len(g) and s["mix"] == mix(g)]
        sts = {("acc" if s["accepted"] else "conf" if s["logE"] <= -LVL else "und") for s in m}
        if len(m) == 0:
            stats["no test"] += 1
            node[g] = ("und", None)
        elif len(sts) > 1:
            stats["ambiguous"] += 1
            node[g] = ("und", None)
        else:
            node[g] = (sts.pop(), m[0]["logE"])
    state, claim = {}, {}
    for c in clients:
        if c not in small:
            state[c] = "absent"
            continue
        st, _ = node[small[c]]
        if st == "acc":
            state[c], claim[c] = "split", ("alone", c)
        elif st == "conf":
            state[c], claim[c] = "conf", small[c]
        else:
            state[c] = "und"
    conf = [(g, node[g][1]) for g in G if node[g][0] == "conf" and any(small.get(c) == g for c in g)]
    root = max(G, key=len) if G else None
    rs = node[root][0] if root is not None else "absent"
    return state, claim, conf, rs


def lf1(claim, leaves):
    det = set(claim)
    grp = defaultdict(set)
    for c, k in claim.items():
        grp[k].add(c)
    f = []
    for t in leaves.values():
        td = frozenset(t & det)
        if td:
            f.append(max((gs._f1(frozenset(g), td)[2] for g in grp.values()), default=0.0))
    return float(np.mean(f)) if f else None


def main():
    sc = {}
    for x in (HERE / "runs.jsonl").read_text().splitlines():
        r = json.loads(x)
        sc[r["run"]] = r["status"]
    R = [json.loads(x) for x in (HERE / "factor" / "rows.jsonl").read_text().splitlines() if x.strip()]
    R = [r for r in R if "error" not in r and r["table"] in ("main", "robustness") and r["block"] not in WITHHELD]
    status = {r["run"]: sc.get(r["run"], sc.get(r["run"].replace("ip1.2", "ip1p2"))) for r in R}
    lost = {json.loads(x)["run"] for x in F.DIS.read_text().splitlines() if json.loads(x).get("early")}
    stats = Counter()
    acc = defaultdict(lambda: {"Pall": np.zeros(5), "Pdet": np.zeros(5), "Fall": [], "Fdet": [], "reads": 0,
                               "rs": Counter(), "cs": Counter(), "runs": set()})
    cov = defaultdict(lambda: [0, 0])                   # (name, bin) -> [claimed client-reads, client-reads]
    confq = defaultdict(Counter)                        # (class, name) -> outcome counts
    rootconf = defaultdict(lambda: [0, 0])              # (class, name) -> [reads root confirmed, reads]
    first = []
    weak = defaultdict(lambda: {"Pall": np.zeros(5), "Pdet": np.zeros(5), "cs": Counter(), "runs": set()})
    logE_unsplit = defaultdict(list)                    # (name, class, bin) -> root log E while unsplit
    for r in R:
        st_run = status[r["run"]]
        if st_run not in ("in", "together"):
            continue
        leaves = {n: set(v["members"]) for n, v in r["truth"].items() if v["level"] == "leaf"}
        leaf_of = {c: n for n, s in leaves.items() for c in s}
        per, eps, _ = F.run_events(r)
        t_first = eps[0]["start"] if eps else 0.0
        cls = "together" if st_run == "together" else "single-leaf" if len(leaves) == 1 else \
            "no leaf" if not leaves else "multi-leaf"
        col = F.seed_col(r["rep"])
        for name in NPRS:
            pe = r["cands"][name]["per_event"]
            tr = r["readers"][name]["trace"]
            seen = {}
            for i in range(len(pe)):
                state, claim, conf, rs = read_states(r, name, i, leaves, leaf_of, stats)
                Pd = pairs(r["clients"], leaf_of, claim)
                rt = [s for s in tr[i]["tests"] if s["depth"] == 0]
                if rt and not rt[0]["accepted"]:
                    logE_unsplit[(name, cls, bin_of(i + 1))].append(rt[0]["logE"])
                if st_run == "in":
                    for key in ((r["table"], col, name),):
                        a = acc[key]
                        a["Pall"] += np.array(pe[i]["P"])
                        a["Pdet"] += Pd
                        fa = per[name][i]["F"]
                        if fa is not None:
                            a["Fall"].append(fa)
                        fd = lf1(claim, leaves)
                        if fd is not None:
                            a["Fdet"].append(fd)
                        a["reads"] += 1
                        a["rs"][rs] += 1
                        a["cs"].update(state.values())
                        a["runs"].add(r["run"])
                    c = cov[(name, bin_of(i + 1))]
                    c[0] += len(claim)
                    c[1] += len(r["clients"])
                    for lab, k in WEAK:
                        if k in r["run"]:
                            w = weak[(lab, name)]
                            w["Pall"] += np.array(pe[i]["P"])
                            w["Pdet"] += Pd
                            w["cs"].update(state.values())
                            w["runs"].add(r["run"])
                for g, le in conf:
                    ls = {leaf_of.get(c, "?") for c in g}
                    out = "correct (one leaf)" if len(ls) == 1 and "?" not in ls else \
                        "mixed with no-leaf clients" if "?" in ls and len(ls - {"?"}) <= 1 else "wrong (>= 2 leaves)"
                    confq[(cls, name)][out] += 1
                rootconf[(cls, name)][0] += rs == "conf"
                rootconf[(cls, name)][1] += 1
                if st_run == "in":
                    for n_, s in leaves.items():
                        if n_ in seen:
                            continue
                        hit = any(set(g) == s for g, _ in conf) or (
                            len(s) == 1 and all(state.get(c) == "split" for c in s))
                        if hit:
                            seen[n_] = (i + 1, per[name][i]["t0"] - t_first)
            if st_run == "in":
                for n_ in leaves:
                    first.append({"cand": name, "nc": len(r["clients"]), "nl": len(leaves),
                                  "ev": seen.get(n_, (None, None))[0], "s": seen.get(n_, (None, None))[1]})
        if st_run == "in":                          # SETS: first read whose output has the leaf as a group
            pe = r["cands"]["SETS-v1.1"]["per_event"]
            for n_, s in leaves.items():
                hit = next((i for i, x in enumerate(pe) if any(set(g) == s for g in (x.get("groups") or []))), None)
                first.append({"cand": "SETS-v1.1", "nc": len(r["clients"]), "nl": len(leaves),
                              "ev": hit + 1 if hit is not None else None,
                              "s": per["SETS-v1.1"][hit]["t0"] - t_first if hit is not None else None})

    used = sorted(r["run"] for r in R if status[r["run"]] in ("in", "together"))
    L = ["# Three-state output what-if (POST-HOC DEVELOPMENT; what-if columns only; frozen candidates unchanged)\n",
         f"Client disconnects (standing rule): {len(set(used) & lost)} of {len(used)} runs had a client whose "
         "connection ended early.\n",
         "Few-runs notice: columns can rest on few runs (run counts in brackets); the always-together class has "
         f"{sum(1 for r in R if status[r['run']] == 'together')} runs in these rows.\n",
         __doc__.split("\n\n", 2)[2].strip().replace("\n", " ") + "\n",
         f"Matching check: groups with no matching test {stats['no test']}, ambiguous {stats['ambiguous']} "
         "(both treated as undetermined).\n"]

    L.append("## Root log E of an unsplit root, by events seen (p10 / p50 / share <= -3; reads)\n")
    L.append("| candidate | class | " + " | ".join(bin_of(a) for a, _ in BINS) + " |")
    L.append("|---" * (2 + len(BINS)) + "|")
    for name in NPRS:
        for cls in ("single-leaf", "multi-leaf", "together"):
            cells = []
            for a, _ in BINS:
                v = logE_unsplit.get((name, cls, bin_of(a)), [])
                cells.append("-" if not v else f"{np.percentile(v, 10):.1f} / {np.median(v):.1f} / "
                                                f"{np.mean(np.array(v) <= -LVL):.2f} ({len(v)})")
            L.append(f"| {name} | {cls} | " + " | ".join(cells) + " |")
    L.append("")

    L.append("## 1. In-scope: states, accuracy on what is claimed, and how much is claimed\n")
    L.append("Pair P / leaf F1: current (all reads, frozen) vs over determined clients only. Read state = state of the "
             "root (split accepted / one group confirmed / undetermined). Client-read shares: split-determined, "
             "confirmed, undetermined, absent; coverage = split + confirmed.\n")
    for tab in ("main", "robustness"):
        L.append(f"### {tab}\n")
        L.append("| candidate | seeds | runs | current pair P / leaf F1 | determined-only pair P / leaf F1 | reads: split "
                 "/ confirmed / undetermined | clients: split / confirmed / undetermined / absent | coverage |")
        L.append("|---" * 8 + "|")
        for name in NPRS:
            for col in ("r1", "r2", "r3+"):
                a = acc.get((tab, col, name))
                if not a:
                    continue
                rs, cs = a["rs"], a["cs"]
                nr, ncl = sum(rs.values()), sum(cs.values())
                L.append(f"| {name} | {col} | {len(a['runs'])} | {F.f3(F.pP(a['Pall']))} / "
                         f"{F.f3(np.mean(a['Fall']) if a['Fall'] else None)} | {F.f3(F.pP(a['Pdet']))} / "
                         f"{F.f3(np.mean(a['Fdet']) if a['Fdet'] else None)} | "
                         f"{rs['acc'] / nr:.2f} / {rs['conf'] / nr:.2f} / {rs['und'] / nr:.2f} | "
                         f"{cs['split'] / ncl:.2f} / {cs['conf'] / ncl:.2f} / {cs['und'] / ncl:.2f} / "
                         f"{cs['absent'] / ncl:.2f} | {(cs['split'] + cs['conf']) / ncl:.2f} |")
        L.append("")
    L.append("### Coverage by events seen (in-scope, main and robustness pooled; share of client-reads with a claim)\n")
    L.append("| candidate | " + " | ".join(bin_of(a) for a, _ in BINS) + " |")
    L.append("|---" * (1 + len(BINS)) + "|")
    for name in NPRS:
        L.append(f"| {name} | " + " | ".join(
            f"{cov[(name, bin_of(a))][0] / cov[(name, bin_of(a))][1]:.2f}" if cov[(name, bin_of(a))][1] else "-"
            for a, _ in BINS) + " |")
    L.append("")

    L.append("## 2. How often \"one group, confirmed\" is right\n")
    L.append("| class | candidate | reads with root confirmed (of reads) | confirmed nodes: correct (one leaf) / wrong "
             "(>= 2 leaves) / mixed with no-leaf clients |")
    L.append("|---|---|---|---|")
    for cls in ("single-leaf", "multi-leaf", "no leaf", "together"):
        for name in NPRS:
            rc = rootconf.get((cls, name))
            if not rc:
                continue
            q = confq[(cls, name)]
            L.append(f"| {cls} | {name} | {rc[0]} ({rc[0] / rc[1]:.2f} of {rc[1]}) | {q['correct (one leaf)']} / "
                     f"{q['wrong (>= 2 leaves)']} / {q['mixed with no-leaf clients']} |")
    L.append("")

    L.append("## 3. Events and seconds until a leaf's group is first determined and correct\n")
    L.append("NPR: a confirmed node equal to the leaf (a one-client leaf: that client split-determined). SETS-v1.1: "
             "the first read whose output (its own repetition-matched groups) has the leaf as a group. p50 / p90 / "
             "range over leaves; \"never\" counted. Seconds from the first planned stimulus.\n")
    for key, lab in (("nc", "clients"), ("nl", "leaves")):
        L.append(f"| candidate | {lab} | leaves | events | s | never |")
        L.append("|---|---|---|---|---|---|")
        for name in NPRS + ("SETS-v1.1",):
            for v in sorted({x[key] for x in first}):
                X = [x for x in first if x["cand"] == name and x[key] == v]
                ev = [x["ev"] for x in X if x["ev"]]
                ss = [x["s"] for x in X if x["s"] is not None]
                q = (lambda a: "-" if not a else f"{np.percentile(a, 50):.1f} / {np.percentile(a, 90):.1f} / "
                     f"{min(a):.1f}-{max(a):.1f}")
                L.append(f"| {name} | {v} | {len(X)} | {q(ev)} | {q(ss)} | {sum(1 for x in X if not x['ev'])} |")
        L.append("")

    L.append("## 4. Weak cells under this rule (in-scope rows of these cells; all seeds pooled)\n")
    L.append("| cells | candidate | runs | current pair P | determined-only pair P | clients: split / confirmed / "
             "undetermined / absent |")
    L.append("|---|---|---|---|---|---|")
    for lab, _ in WEAK:
        for name in NPRS:
            w = weak.get((lab, name))
            if not w:
                L.append(f"| {lab} | {name} | 0 | - | - | - |")
                continue
            cs = w["cs"]
            n = sum(cs.values())
            L.append(f"| {lab} | {name} | {len(w['runs'])} | {F.f3(F.pP(w['Pall']))} | {F.f3(F.pP(w['Pdet']))} | "
                     f"{cs['split'] / n:.2f} / {cs['conf'] / n:.2f} / {cs['und'] / n:.2f} / {cs['absent'] / n:.2f} |")
    L.append("")
    (HERE / "threestate.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())

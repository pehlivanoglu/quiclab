#!/usr/bin/env python3
"""What-if "untested root = no group" (user 2026-11-20; POST-HOC, what-if columns only; frozen candidates, scores and
rules unchanged). From factor/rows.jsonl (frozen-equal NPR read traces and per-event groups; no re-run).

    noroot.py   -> noroot.md

Rule: a client carries a group claim at a read only once it is in a group created by an accepted split, i.e. only
when the root's split test at that read is accepted (every non-root output group exists because its parent was
accepted). Then its claim is its smallest group (frozen pair rule, diag.pair_loop), a client in an unlisted one-member
half being alone. Root not accepted (untested or log E below the level): no client has a claim; all pairs are unclaimed.
Pair P = TP / (TP + FP) over claimed pairs (as frozen). Pair recall = TP / all same-leaf pairs of the run's clients
(unclaimed same-leaf pairs count as missed: recall 0 for a read with no claim, not excluded); the same definition is
used for the current numbers and for SETS-v1.1, so the columns compare. Leaf F1 = frozen rule (mean over truth leaves
of the best F1 over the output groups; no group: 0) with the output groups = the non-root groups under the what-if.
SETS-v1.1 as it is (its own output; no what-if).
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
from factor_report import diag  # noqa: E402
from threestate import pairs  # noqa: E402

CANDS = ("NPR-B", "NPR-A", "SETS-v1.1")
WITHHELD = ("L3", "L4", "L5", "L6")


def same_leaf_pairs(clients, leaf_of):
    return sum(1 for i, a in enumerate(clients) for b in clients[i + 1:]
               if leaf_of.get(a) is not None and leaf_of.get(a) == leaf_of.get(b))


def main():
    sc = {json.loads(x)["run"]: json.loads(x) for x in (HERE / "runs.jsonl").read_text().splitlines()}
    st = lambda run: sc.get(run, sc.get(run.replace("ip1.2", "ip1p2")))  # noqa: E731
    R = [json.loads(x) for x in (HERE / "factor" / "rows.jsonl").read_text().splitlines() if x.strip()]
    R = [r for r in R if "error" not in r and r["table"] in ("main", "robustness") and r["block"] not in WITHHELD
         and st(r["run"])["status"] == "in"]
    lost = {json.loads(x)["run"] for x in F.DIS.read_text().splitlines() if json.loads(x).get("early")}
    A = defaultdict(lambda: {"cur": np.zeros(5), "wi": np.zeros(5), "same": 0, "Fcur": [], "Fwi": [], "runs": set(),
                             "never": set(), "cr": 0, "cr_none": 0})
    for r in R:
        leaves = {n: set(v["members"]) for n, v in r["truth"].items() if v["level"] == "leaf"}
        leaf_of = {c: n for n, s in leaves.items() for c in s}
        per, _, _ = F.run_events(r)
        nl = len(leaves)
        kind = "no leaf" if nl == 0 else "single leaf" if nl == 1 else ">= 2 leaves"
        sp = same_leaf_pairs(r["clients"], leaf_of)
        for name in CANDS:
            pe = r["cands"][name]["per_event"]
            claimed_any = False
            for key in ((r["table"], F.seed_col(r["rep"]), name, "all"), (r["table"], F.seed_col(r["rep"]), name, kind)):
                A[key]["runs"].add(r["run"])
            for i, x in enumerate(pe):
                P = np.array(x["P"])
                if name.startswith("NPR"):
                    t = r["readers"][name]["trace"][i]
                    acc = bool(t["tests"]) and any(s["depth"] == 0 and s["accepted"] for s in t["tests"])
                    G = [frozenset(g) for g in (x.get("groups") or [])]
                    _, _, small, _ = diag.pair_loop(r["clients"], leaves, G, set())
                    if acc:
                        root = max(G, key=len)
                        claim = {c: (g if g != root else ("alone", c)) for c, g in small.items()}
                        Gw = [g for g in G if g != root]
                    else:
                        claim, Gw = {}, []
                    Pw = pairs(r["clients"], leaf_of, claim)
                    Fw = F.leaf_f1_groups(Gw, leaves) if leaves else None
                    ncl = len(claim)
                else:
                    Pw, Fw, ncl = P, per[name][i]["F"], sum(1 for c in r["clients"]
                                                            if any(c in g for g in (x.get("groups") or [])))
                claimed_any |= ncl > 0
                for key in ((r["table"], F.seed_col(r["rep"]), name, "all"),
                            (r["table"], F.seed_col(r["rep"]), name, kind)):
                    a = A[key]
                    a["cur"] += P
                    a["wi"] += Pw
                    a["same"] += sp
                    if per[name][i]["F"] is not None:
                        a["Fcur"].append(per[name][i]["F"])
                    if Fw is not None:
                        a["Fwi"].append(Fw)
                    a["cr"] += len(r["clients"])
                    a["cr_none"] += len(r["clients"]) - ncl
            if not claimed_any:
                for key in ((r["table"], F.seed_col(r["rep"]), name, "all"),
                            (r["table"], F.seed_col(r["rep"]), name, kind)):
                    A[key]["never"].add(r["run"])

    def pr(P, same):
        return (F.f3(F.pP(P)), F.f3(P[0] / same if same else None))
    used = sorted({r["run"] for r in R})
    L = ["# What-if: untested root reported as \"no group\" (POST-HOC; what-if columns only; frozen numbers unchanged)\n",
         f"Client disconnects (standing rule): {len(set(used) & lost)} of {len(used)} runs had a client whose "
         "connection ended early.\n",
         "Few-runs notice: columns can rest on few runs (run counts in brackets).\n",
         __doc__.split("\n\n", 2)[2].strip().replace("\n", " ") + "\n"]
    for tab in ("main", "robustness"):
        L.append(f"## {tab} (in-scope validation runs)\n")
        L.append("| truth | candidate | seeds | runs | current pair P / recall / leaf F1 | what-if pair P / recall / leaf "
                 "F1 | runs with no group ever claimed (what-if) | client-reads with no claim (what-if) |")
        L.append("|---" * 8 + "|")
        for kind in ("all", "single leaf", ">= 2 leaves", "no leaf"):
            for name in CANDS:
                for col in ("r1", "r2", "r3+"):
                    a = A.get((tab, col, name, kind))
                    if not a or not a["runs"]:
                        continue
                    pc, rc = pr(a["cur"], a["same"])
                    pw, rw = pr(a["wi"], a["same"])
                    nr = len(a["runs"])
                    L.append(f"| {kind} | {name} | {col} | {nr} | {pc} / {rc} / "
                             f"{F.f3(np.mean(a['Fcur']) if a['Fcur'] else None)} | {pw} / {rw} / "
                             f"{F.f3(np.mean(a['Fwi']) if a['Fwi'] else None)} | {len(a['never'])} ({len(a['never']) / nr:.2f}) | "
                             f"{(a['cr_none'] / a['cr'] if a['cr'] else float('nan')):.2f} |")
        L.append("")
    L.append("## In-scope runs with a single-leaf truth, per campaign\n")
    L.append("Validation rows (frozen truth, truth_sets): truth leaves per in-scope run of the A.4 main / robustness "
             "tables. All in-scope runs (plan only, scope v3 runs.jsonl: leaf egresses of the plan; fq_codel / cake "
             "truth can have fewer leaves than the plan, see the validation column).\n")
    L.append("| campaign | validation runs in scope | truth single leaf | truth >= 2 leaves | truth no leaf | all in-scope "
             "runs (plan) | plan single leaf | plan >= 2 leaves |")
    L.append("|---" * 8 + "|")
    vc = defaultdict(Counter)
    for r in R:
        nl = sum(1 for v in r["truth"].values() if v["level"] == "leaf")
        vc[st(r["run"])["campaign"]]["one" if nl == 1 else "none" if nl == 0 else "many"] += 1
    pc_ = defaultdict(Counter)
    for x in sc.values():
        if x["status"] == "in" and x["block"] not in WITHHELD:
            pc_[x["campaign"]]["one" if x["n_leaves"] == 1 else "many" if x["n_leaves"] >= 2 else "none"] += 1
    for camp in sorted(set(vc) | set(pc_)):
        v, p = vc[camp], pc_[camp]
        L.append(f"| {camp} | {sum(v.values())} | {v['one']} | {v['many']} | {v['none']} | {sum(p.values())} | "
                 f"{p['one']} | {p['many']} |")
    L.append(f"| all | {sum(sum(v.values()) for v in vc.values())} | {sum(v['one'] for v in vc.values())} | "
             f"{sum(v['many'] for v in vc.values())} | {sum(v['none'] for v in vc.values())} | "
             f"{sum(sum(p.values()) for p in pc_.values())} | {sum(p['one'] for p in pc_.values())} | "
             f"{sum(p['many'] for p in pc_.values())} |")
    L.append("")
    (HERE / "noroot.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())

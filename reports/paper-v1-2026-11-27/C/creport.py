"""Tables of Part C from C/read-rows.jsonl -> ../C-grouping-v3.md and C/*.csv."""
from __future__ import annotations

import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REP = HERE.parents[1]
NPRC = REP / "npr-2026-11-17" / "incr" / "nprc"
sys.path[:0] = [str(NPRC)]
import evwin_report as EVR  # noqa: E402

CL = (("< 10", 2, 9), ("10-49", 10, 49), ("50-199", 50, 199), (">= 200", 200, 10 ** 9))
B2 = REP / "paper-v1-2026-11-26" / "B2" / "read-rows.jsonl"


def jl(f):
    return [json.loads(x) for x in Path(f).read_text().splitlines() if x.strip() and '"error"' not in x[:300]]


def cls(it):
    out = []
    for _, lo, hi in CL:
        v, nv = [], 0
        for p, x in it:
            for n, sz in p["leaves"].items():
                if lo <= sz <= hi:
                    f = x["first"].get(n)
                    if f:
                        v.append(f[1])
                    else:
                        nv += 1
        out.append("-" if not v and not nv else (f"{np.median(v):.0f} / {np.percentile(v, 90):.0f}" if v else "- / -") + f"; never {nv}/{len(v) + nv}")
    return out


def dsets(R):
    """data set label -> predicate on a read row."""
    teacup = lambda r: "-L8-hytb-" in r["run"]  # noqa: E731
    S = {"emulation dev (77)": lambda r: r["set"] == "emulation",
         "emulation held-out (107)": lambda r: r["set"] == "emulation, held-out",
         "emulation held-out without teacup": lambda r: r["set"] == "emulation, held-out" and not teacup(r),
         "K6 E2 (hhier, GOP 500 / 2000)": lambda r: r["set"] == "K6 E2 (GOP)",
         "K6 E3 CoDel (hconc, gsize2)": lambda r: r["set"].startswith("K6 E3") and "-codel-" in r["run"],
         "K6 E3 fq_codel (hconc, huneven)": lambda r: r["set"].startswith("K6 E3") and "-fq_codel-" in r["run"]}
    # simulation sets keyed by (set, detector): frozen keeps its label, other detectors are labelled; never pooled
    for s, det in sorted({(r["set"], r.get("detector", "frozen")) for r in R if r["set"].startswith("simulation")}):
        S[s if det == "frozen" else f"{s}, detector {det}"] = (
            lambda r, s=s, det=det: r["set"] == s and r.get("detector", "frozen") == det)
    return S


def fb_table(R):
    L = ["## C3. Grouping tables (refine/corr layout)", "",
         "FlowBot P/R/F1 by the leaf's own events at k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | not placed | "
         "µs per event mean / p90 | separation event per leaf-size class (median / p90 own events; never / leaves). Readers R1 = v1, "
         "R2 = v1 + alone counter, R3 = v1s (tolerance 0.05, 95 %). Marks b, quiet-time 0.5 s / 1.5 s, correction (a). Simulation rows: "
         "onsets of the **frozen detector** (note C1). Baseline rows (RFC 8382 / dcSBD / DCW) from B2 of 2026-11-26, read at the frozen "
         "detector's event closes.", ""]
    base = jl(B2) if B2.exists() else []
    for name, pred in dsets(R).items():
        rs = [r for r in R if pred(r)]
        if not rs:
            continue
        few = " **FEW RUNS**" if len({r["run"] for r in rs}) < 3 else ""
        L += [f"### {name}{few}", "",
              "| detector | reader | runs | FlowBot P/R/F1, k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | not placed | µs per event | "
              + " | ".join(c[0] for c in CL) + " |", "|---|---|---|---|---|---|---|---|---|" + "---|" * len(CL)]
        for det in ("frozen", "v3"):
            for rd in ("R1", "R2", "R3"):
                if det == "frozen" and rd != "R1" and not name.startswith("simulation"):
                    continue
                it = [(p, x) for p in rs if p["detector"] == det for x in p["rows"] if x["reader"] == rd]
                if not it:
                    continue
                c = np.concatenate([np.array(x["cost_ms"]) for _, x in it]) if it else np.array([0.0])
                dl = "frozen detector" if det == "frozen" else "detector v3"
                L.append(f"| {dl} | {rd} | {len(it)} | {EVR.fb_row(it)} | {1000 * c.mean():.0f} / {1000 * np.percentile(c, 90):.0f} | " + " | ".join(cls(it)) + " |")
        if name.startswith("emulation dev") or name.startswith("emulation held-out (107)"):
            st = "emulation" if "dev" in name else "emulation, held-out"
            for m, lb in (("rmcat_sbd", "RFC 8382 SBD"), ("dc_sbd", "dcSBD"), ("dcw", "DCW")):
                it = [(p, x) for p in base if p["set"] == st for x in p["rows"] if x["reader"] == m]
                if it:
                    L.append(f"| baseline (frozen event instants) | {lb} | {len(it)} | {EVR.fb_row(it)} | - | " + " | ".join(cls(it)) + " |")
        L.append("")
    return L


def c4_table(R):
    L = ["## C4. Alone cuts, single-client leaves, single-alarm events", "",
         "Alone cut = a single client cut out because it was marked alone: R1 the hard cut of a block with exactly one marked judged "
         "member (k = 1 < n - k); R2 the alone counter's cut (a > u(e)); R3 v1s's false-alarm-side deviation cut of one client. "
         "'Real queueing on its own path' = a GT1 episode on one of the client's own hops (+-0.5 s) overlapping the event [t0, close] "
         "(the fa-split rule, with the event window for the client's onset, which the event list does not keep). Separation of a "
         "single-client leaf (true single-client leaf or private bottleneck) = the first event after which the client is alone in its "
         "block, counted in that leaf's own events.", "",
         "| data set | detector | reader | runs | alone cuts per run mean / median / max | per flow-hour | with real queueing on own path | "
         "single-client leaves separated at own event median / p90 (never / leaves) | R2 at the cut: e / a / u(e) median | alone marks never "
         "cut | single-alarm events per run | R1 alone cuts from single-alarm events per run |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    rows = []
    for name, pred in dsets(R).items():
        for det in ("v3", "frozen"):
            rs = [r for r in R if pred(r) and r["detector"] == det]
            if not rs:
                continue
            for rd in ("R1", "R2", "R3"):
                xs = [(p, next(x for x in p["rows"] if x["reader"] == rd)) for p in rs]
                n = [len(x["alone_cuts"]) for _, x in xs]
                fh = sum(p["clients"] * (p["duration_s"] or 0) for p, _ in xs) / 3600
                real = [c["real_queue"] for _, x in xs for c in x["alone_cuts"]]
                sep, nev, tot = [], 0, 0
                for _, x in xs:
                    for lf in x["single_leaves"]:
                        tot += 1
                        if lf in x["single_sep"]:
                            sep.append(x["single_sep"][lf][1])
                        else:
                            nev += 1
                info = [c["info"] for _, x in xs for c in x["alone_cuts"] if c["info"]]
                eau = " / ".join(f"{np.median([i[j] for i in info]):.0f}" for j in range(3)) if info else "-"
                never = sum(x["alone_marks_never_cut"] for _, x in xs)
                sae = np.mean([p["single_alarm_events"] for p, _ in xs])
                sac = np.mean([sum(c["single_alarm_event"] for c in x["alone_cuts"]) for _, x in xs]) if rd == "R1" else None
                sp = f"{np.median(sep):.0f} / {np.percentile(sep, 90):.0f} ({nev} / {tot})" if sep else (f"- ({nev} / {tot})" if tot else "-")
                L.append(f"| {name} | {'v3' if det == 'v3' else 'frozen'} | {rd} | {len(xs)} | {np.mean(n):.2f} / {np.median(n):.0f} / {max(n)} | "
                         f"{sum(n) / fh:.3f} | {np.mean(real):.2f} ({sum(real)} of {len(real)}) | {sp} | {eau if rd == 'R2' else '-'} | "
                         f"{never} | {sae:.2f} | {'-' if sac is None else f'{sac:.2f}'} |" if real else
                         f"| {name} | {'v3' if det == 'v3' else 'frozen'} | {rd} | {len(xs)} | {np.mean(n):.2f} / {np.median(n):.0f} / {max(n)} | "
                         f"{sum(n) / fh:.3f} | - | {sp} | {eau if rd == 'R2' else '-'} | {never} | {sae:.2f} | {'-' if sac is None else f'{sac:.2f}'} |")
                rows.append({"set": name, "detector": det, "reader": rd, "runs": len(xs), "alone_cuts": sum(n), "flow_hours": fh,
                             "real_queue_share": float(np.mean(real)) if real else None})
    with (HERE / "c4.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return L + [""]


def c5_table(R):
    L = ["## C5. Long sessions: alone cuts per client-hour by bitrate (existing runs only)", "",
         "Rate = alone cuts / client-hours (client x run duration) pooled over the emulation sets with detector v3 (dev + held-out + K6). "
         "'Wrong' = the cut client's true leaf has >= 2 clients (a cut out of a correct group). Share cut after T (estimate, G) = "
         "1 - exp(-rate x T): it assumes a constant rate per client and hour, independent of the run's length and of earlier cuts, "
         "and the runs here are 2-16 min long, so 1 h and 2 h are extrapolations.", "",
         "| reader | bitrate kb/s | client-hours | alone cuts (wrong) | rate per client-hour all / wrong | share cut after 1 h all / wrong | after 2 h all / wrong |",
         "|---|---|---|---|---|---|---|"]
    em = [r for r in R if r["detector"] == "v3" and not r["set"].startswith("simulation")]
    for rd in ("R1", "R2"):
        ch, cuts, wrong = defaultdict(float), defaultdict(int), defaultdict(int)
        for p in em:
            x = next(x for x in p["rows"] if x["reader"] == rd)
            for c, b in p["rates"].items():
                ch[b] += (p["duration_s"] or 0) / 3600
            for c in x["alone_cuts"]:
                cuts[c["rate"]] += 1
                wrong[c["rate"]] += c["leaf_size"] >= 2
        for b in sorted(k for k in ch if k):
            ra, rw = cuts[b] / ch[b], wrong[b] / ch[b]
            L.append(f"| {rd} | {b} | {ch[b]:.1f} | {cuts[b]} ({wrong[b]}) | {ra:.3f} / {rw:.3f} | {1 - math.exp(-ra):.3f} / {1 - math.exp(-rw):.3f} | "
                     f"{1 - math.exp(-2 * ra):.3f} / {1 - math.exp(-2 * rw):.3f} |")
    return L + [""]


def c6_table(R):
    """C6 scoring on runs with a true internal link."""
    out = {"frag": defaultdict(int), "a": defaultdict(lambda: [0, 0, 0, 0]), "a3": defaultdict(lambda: [0, 0]), "b": defaultdict(list), "bnone": defaultdict(lambda: [0, 0]),
           "lb_ok": defaultdict(list), "lb_bad": defaultdict(list)}
    runs_used, groups_up, groups_noup = set(), 0, 0
    d_indep = d_total = d_frag = d_up = nest = overl = disj = 0
    ncand, ms = [], []
    for p in R:
        if p["detector"] != ("frozen" if p["set"].startswith("simulation") else "v3"):
            continue
        x = next(x for x in p["rows"] if x["reader"] == "R1")
        c6 = x.get("c6")
        if not c6 or not p.get("egress"):
            continue
        eg = [e for e in p["egress"] if e["shaped"]]
        # true leaves: the smallest shaped egress of each client; uppers: shaped egresses containing >= 2 of them
        minimal = []
        for e in eg:
            s = set(e["clients"])
            if not any(set(f["clients"]) < s for f in eg):
                minimal.append(frozenset(s))
        uppers = [frozenset(e["clients"]) for e in eg if sum(1 for m in minimal if m < set(e["clients"])) >= 2]
        internal = any(t in p["run"] for t in ("hhier", "hdepth", "huneven"))   # the note's topologies, also without a shaped upper
        if not uppers and not internal:
            continue
        runs_used.add((p["set"], p["run"]))
        leaf_of = {c: m for m in minimal for c in m}
        groups = {g: set(m) for g, m in c6["groups"].items()}

        def leaf_g(g):
            cnt = defaultdict(int)
            for c in groups.get(g, ()):
                if c in leaf_of:
                    cnt[leaf_of[c]] += 1
            return max(cnt, key=cnt.get) if cnt else None

        def leafset(S):
            return frozenset(leaf_g(g) for g in S) - {None}

        under = {u: frozenset(m for m in minimal if m <= u) for u in uppers}
        for g, sn in c6["snap"].items():
            lf = leaf_g(g)
            if lf is None:
                continue
            anc = sorted([u for u in uppers if lf <= u], key=len)
            for k, v in sn.items():
                frag = [t for t in v["top"] if len(leafset(t[3])) < 2]   # fragments of one leaf: not an upper candidate
                out["frag"][k] += len(frag)
                top = [t for t in v["top"] if len(leafset(t[3])) >= 2]
                if anc:
                    if k == "end":
                        groups_up += 1
                    a = out["a"][k]
                    ls = [leafset(t[3]) for t in top]
                    a[0] += 1
                    a[1] += bool(ls) and ls[0] == under[anc[0]]
                    a[2] += any(x == under[anc[0]] for x in ls[:2])
                    a[3] += bool(ls) and any(ls[0] == under[u] for u in anc)
                    if len(anc) >= 2:
                        a3 = out["a3"][k]
                        a3[0] += 1
                        a3[1] += len(ls) >= 2 and {ls[0], ls[1]} == {under[anc[0]], under[anc[1]]}
                    if top:
                        (out["lb_ok"] if ls[0] in {under[u] for u in anc} else out["lb_bad"])[k].append(top[0][0])
                else:
                    if k == "end":
                        groups_noup += 1
                    out["bnone"][k][0] += 1
                    if top:
                        out["b"][k].append(top[0][0])
                        out["lb_bad"][k].append(top[0][0])
                    else:
                        out["bnone"][k][1] += 1
        cands = [frozenset(S) for S in c6["cand_end"]]
        for S in cands:
            ls = leafset(S)
            if len(ls) < 2:
                d_frag += 1
            else:
                d_total += 1
                hit = any(ls == under[u] for u in uppers)
                d_up += hit
                d_indep += not hit
        for i in range(len(cands)):
            for j in range(i + 1, len(cands)):
                a, b = cands[i], cands[j]
                if a <= b or b <= a:
                    nest += 1
                elif a & b:
                    overl += 1
                else:
                    disj += 1
        ncand += list(c6["n_cand_end"].values())
        ms.append(c6["ms_per_event"])
    K = ("2", "3", "5", "10", "end")
    q = lambda v: f"{np.median(v):.2f} / {np.percentile(v, 90):.2f} / {max(v):.2f}" if v else "-"  # noqa: E731
    L = ["## C6. Upper groups (side output of R1; the partition is unchanged)", "",
         "Covered group = a block kept whole with its marked side in an event (marked members present, not cut, marked side the "
         "majority or all marked); a covered block id stands for its final descendants. Candidate sets = the covered sets observed "
         "(>= 2 final groups; FLAG: not every subset); j = events covering all groups of S, m = events covering at least one; "
         "lower bound = one-sided 95 % Clopper-Pearson of j / m; candidates ranked by it. Snapshots after the group's 2nd / 3rd / "
         "5th / 10th covering event (only the events up to then) and at the end. Truth: leaves = the smallest shaped egresses, true "
         "upper links = shaped egresses containing >= 2 leaves (from the plan); a group's leaf = the leaf of most of its clients. "
         "Runs: hhier / hdepth / huneven runs and every run with a true upper link (emulation with detector v3, simulation with the "
         "frozen detector). Candidates that are fragments of one true leaf (R1 split that leaf into several groups) are counted apart "
         "and not ranked (FLAG); the first / second candidate is the best-ranked set over >= 2 leaves.", "",
         f"Runs used: {len(runs_used)} ({sorted({s for s, _ in runs_used})}). Groups at the end: {groups_up} with a true upper link, "
         f"{groups_noup} without.", "",
         "### a. Groups with a true upper link", "",
         "| after | groups | top-1 = nearest upper link | top-2 contains it | top-1 = any true ancestor | three-level: groups / first two = the two ancestors |",
         "|---|---|---|---|---|---|"]
    for k in K:
        a, a3 = out["a"][k], out["a3"][k]
        if a[0]:
            L.append(f"| {k} | {a[0]} | {a[1] / a[0]:.3f} | {a[2] / a[0]:.3f} | {a[3] / a[0]:.3f} | {a3[0]} / {(a3[1] / a3[0]) if a3[0] else float('nan'):.3f} |")
    L += ["", "### b. Groups without a true upper link (in the same runs)", "",
          "| after | groups | lower bound of the first candidate median / p90 / max | no candidate |", "|---|---|---|---|"]
    for k in K:
        bn = out["bnone"][k]
        if bn[0]:
            L.append(f"| {k} | {bn[0]} | {q(out['b'][k])} | {bn[1]} ({bn[1] / bn[0]:.3f}) |")
    L += ["", "### c. Lower bound of the first candidate: correct (a true ancestor) vs wrong (incl. every candidate of a group without "
          "an upper link); no cut-off chosen", "", "| after | correct: n, p10 / p50 / p90 | wrong: n, p10 / p50 / p90 |", "|---|---|---|"]
    p3 = lambda v: f"{len(v)}, " + " / ".join(f"{np.percentile(v, x):.2f}" for x in (10, 50, 90)) if v else "0"  # noqa: E731
    for k in K:
        L.append(f"| {k} | {p3(out['lb_ok'][k])} | {p3(out['lb_bad'][k])} |")
    L += ["", "### d. Candidate sets", "",
          f"- Candidate sets at the end: {d_frag + d_total}. Fragments of one true leaf (the leaf split into several groups; not ranked as "
          f"upper candidates): {d_frag}. Sets over >= 2 leaves: {d_total}; equal to a true upper link: {d_up}; matching none (two or "
          f"more independent links congested at the same moment, or leaves of different upper links): {d_indep} ({d_indep / max(1, d_total):.3f}).",
          f"- Pairs of candidate sets within a run: nested {nest}, overlapping (not nested) {overl}, disjoint {disj}.",
          f"- Candidates per group at the end: mean {np.mean(ncand):.1f}, median {np.median(ncand):.0f}, max {max(ncand) if ncand else 0}."
          if ncand else "- no candidates",
          f"- Extra time of the side output per event (computed at the end of the run): median {np.median(ms):.3f} ms, max {max(ms):.3f} ms." if ms else "", ""]
    return L


def _struct(p):
    """true leaves {name: set}, uppers [(hop, leaf names)] of one run."""
    leaves = {n: set(m) for n, m in p.get("leaf_members", {}).items()}
    ups = []
    for e in p.get("egress", []):
        if not e["shaped"]:
            continue
        cs = set(e["clients"])
        under = sorted(n for n, m in leaves.items() if m and m <= cs)
        if len(under) >= 2:
            ups.append((e["hop"], under))
    return leaves, ups


def _comp(g, leaves):
    cnt = defaultdict(int)
    for c in g:
        n = next((n for n, m in leaves.items() if c in m), "?")
        cnt[n] += 1
    return dict(sorted(cnt.items()))


def _fmt_comp(cmp, leaves):
    return " + ".join(f"{n}({k}/{len(leaves.get(n, ())) or '?'})" for n, k in cmp.items())


def groups_summary(R):
    L = ["## True groups vs found groups (end of run)", "",
         "Per data set and reader: true leaves (groups of >= 1 client), the groups found at the end, how many found groups are exactly a "
         "true leaf, how many mix clients of two or more leaves, how many true leaves are spread over two or more found groups, and "
         "clients left pending (in no group). Per-run listing with the C6 top-2 upper-group candidates: `C-groups-per-run.md`.", "",
         "| data set | detector | reader | runs | true leaves | found groups | exactly a true leaf | mixing leaves | leaves split over groups | clients pending |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for name, pred in dsets(R).items():
        for det in ("v3", "frozen"):
            rs = [r for r in R if pred(r) and r["detector"] == det and r.get("leaf_members")]
            if not rs:
                continue
            for rd in ("R1", "R2", "R3"):
                tl = fg = ex = mx = sp = pe = 0
                for p in rs:
                    x = next(x for x in p["rows"] if x["reader"] == rd)
                    leaves, _ = _struct(p)
                    tl += len(leaves)
                    fg += len(x["final_groups"])
                    seen = defaultdict(int)
                    for g in x["final_groups"]:
                        cmp = _comp(g, leaves)
                        if len(cmp) == 1:
                            n = next(iter(cmp))
                            ex += set(g) == leaves.get(n, set())
                        else:
                            mx += 1
                        for n in cmp:
                            seen[n] += 1
                    sp += sum(1 for v in seen.values() if v >= 2)
                    pe += len(x.get("pending_end", []))
                L.append(f"| {name} | {det} | {rd} | {len(rs)} | {tl} | {fg} | {ex} | {mx} | {sp} | {pe} |")
    return L + [""]


def groups_appendix(R):
    L = ["# Part C appendix: true groups vs found groups per run, with the C6 top-2 candidates", "",
         "Per run: the true structure (leaves with their clients' count; upper links = shaped egresses over >= 2 leaves, from the plan); "
         "the groups R1 and R2 found at the end, each written as its composition in true leaves (leaf(clients in the group / clients of "
         "the leaf)); for each R1 group the first two C6 candidates: the set of groups covered together, written as the leaves of those "
         "groups, with the one-sided 95 % Clopper-Pearson lower bound of j / m and j / m. Emulation: detector v3; simulation: frozen "
         "detector. All values measured.", ""]
    for name, pred in dsets(R).items():
        rs = sorted([r for r in R if pred(r) and r["detector"] == ("frozen" if name.startswith("simulation") else "v3")], key=lambda r: r["run"])
        if not rs:
            continue
        L += [f"## {name}", ""]
        for p in rs:
            leaves, ups = _struct(p)
            r1 = next(x for x in p["rows"] if x["reader"] == "R1")
            r2 = next(x for x in p["rows"] if x["reader"] == "R2")
            L += [f"### {p['run']}", "",
                  "- true leaves: " + ", ".join(f"{n}({len(m)})" for n, m in sorted(leaves.items())),
                  "- true upper links: " + ("; ".join(f"{h}: {' + '.join(u)}" for h, u in ups) if ups else "none"), ""]
            c6 = r1.get("c6") or {}
            gid = {tuple(m): g for g, m in c6.get("groups", {}).items()}
            L += ["| R1 group | C6 candidate 1: leaves, lower bound (j / m) | C6 candidate 2 |", "|---|---|---|"]
            for g in r1["final_groups"]:
                cid = gid.get(tuple(g))
                cand = []
                if cid is not None:
                    for t in c6["snap"].get(cid, {}).get("end", {}).get("top", []):
                        lb, j, m, S = t
                        ls = sorted({n for x in S for n in _comp(c6["groups"].get(x, []), leaves)})
                        cand.append(f"{' + '.join(ls)}: {lb:.2f} ({j} / {m})")
                cand += ["-"] * (2 - len(cand))
                L.append(f"| {_fmt_comp(_comp(g, leaves), leaves)} | {cand[0]} | {cand[1]} |")
            L += ["", "R2 groups: " + "; ".join(_fmt_comp(_comp(g, leaves), leaves) for g in r2["final_groups"]), ""]
    (HERE.parent / "C-groups-per-run.md").write_text("\n".join(L) + "\n")


def main():
    R = jl(HERE / "read-rows.jsonl")
    errs = [x for x in (HERE / "read-rows.jsonl").read_text().splitlines() if '"error"' in x[:300]]
    L = ["# Part C: grouping with detector v3 (note 2026-11-27 12:00, with the C6 addition)", "",
         f"Event lists read: {len(R)} ({len(errs)} errors). Emulation onsets with detector v3 (`C/cbuild.py`: the grouping chain unchanged, "
         "shadow_v2_frozen.episodes replaced in process by scripts/shadow_v3.episodes; correction (a)); emulation rows with the frozen "
         "detector = refine/corr's event lists. Simulation: frozen detector. Readers `C/readers.py` (R1 / R3 identical to errread3 v1 / "
         "v1s, checked on 30 runs). All values measured (M) unless marked.", ""]
    L += groups_summary(R) + fb_table(R) + c4_table(R) + c5_table(R) + c6_table(R)
    for title, sel in (("emulation only (detector v3)", lambda r: not r["set"].startswith("simulation")),
                       ("simulation only (frozen detector)", lambda r: r["set"].startswith("simulation"))):
        sub = c6_table([r for r in R if sel(r)])
        L += [f"## C6, {title}", ""] + [x for x in sub[2:] if not x.startswith("Covered group")]
    groups_appendix(R)
    L += ["## Decisions waiting for the user", "",
          "1. R2's open details as chosen in `C/readers.py` (alone = k = 1 < n - k; n = 2 excluded; e counts every kept judged event; u(e) "
          "with the miss side's 0.05 / 95 %, so u(1) = 0: a client marked alone in its first judged event is cut at once).",
          "2. C6: candidate sets = observed covered sets (not all subsets); whether a lower-bound cut-off is wanted (section c shows the "
          "two distributions; none chosen).",
          "3. Whether K6 E2 / E3 join the dev or the held-out set."]
    (HERE.parent / "C-grouping-v3.md").write_text("\n".join(L) + "\n")
    print("written")

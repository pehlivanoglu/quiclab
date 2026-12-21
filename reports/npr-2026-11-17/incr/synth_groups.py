#!/usr/bin/env python3
"""Groups on the synthetic 1000-client input up to event 700 (user 2026-11-22, item 1 of the over-splitting note).

    synth_groups.py run npr-b|npr-a|sets   -> synth-groups-<reader>.jsonl   (one line per event: cpu, n groups;
                                              the full group list at events 50 / 100 / 300 / 500 / 700)
    synth_groups.py report                 -> synth-groups.md

Input: cost1000's synthetic model (step3.synth, N 1000, leaves 10 / 50 / 100 / 340 / 500, m 0.011, f 0.001, rho 0.4,
NA 0.111, seed 1), events 1-700 (the generator draws sequentially; EVENTS raised as cost_incr.py does).
Readers: NPR-B = incremental NPR-B (npr_b_incr.ReaderBIncr; identical groups to frozen NPR-B, equivalence PASS on 263
runs); NPR-A = frozen npr_var "A-m0.20-f0.05"; SETS = frozen SETS rule on these E1-0.5-style events
(candidates.run("SETS@E1-0.5"), k = 2; the synthetic events carry no onset times, so SETS-v1.1's own E0 events cannot
be formed). alpha 0.05. One read per event (as cost_incr.py).
Scoring at each mark: a4-diag pair_loop (smallest output group per client; same leaf = same true leaf), leaf F1
(factor_report.leaf_f1_groups), number of groups against the true structure, and per true leaf its fragments = the
distinct smallest groups among its clients (clients in no group counted apart).
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
NPRD = HERE.parent
sys.path[:0] = [str(HERE)]
import npr_b_incr  # noqa: E402,F401  (puts the frozen copies first on sys.path and imports them, as cost_incr.py)
import candidates  # noqa: E402,F401  (frozen copy)
import npr_var  # noqa: E402,F401
import step12  # noqa: E402,F401
sys.path += [str(NPRD), str(NPRD / "a4-diag"), str(NPRD.parent / "scope-2026-11-20")]   # step3 / cost1000 (input only)
MARKS = (50, 100, 300, 500, 700)
LIMIT_S = 3600.0   # 1 h of CPU per reader and input (user 2026-11-22); the curve up to there is kept
UPTO = 700
ALPHA = 0.05


RHO = None     # --rho X: the same model and seed with intra-event correlation X (the rho = 0 control); None = cost1000's


HET = False    # --het: per-client miss / false-alarm / NA rates resampled from the testbed pool (nprc/het-rates.json)
POOL = ""      # --pool NAME: nprc/het-rates-NAME.json instead (het2.py pools, e.g. m2-comb); implies --het


def synth():
    import cost1000
    import step3
    step3.EVENTS = UPTO
    rho = cost1000.RHO if RHO is None else RHO
    if HET:
        return synth_het(cost1000, step3, rho)
    return step3.synth(cost1000.N, cost1000.SIZES, cost1000.M, cost1000.F, rho, cost1000.NA, cost1000.SEED)


def synth_het(cost1000, step3, rho):
    """cost1000's model (same leaves, P_UP, PI_LEAF, seed) with client heterogeneity: every client gets the
    (miss, false-alarm, NA) rates of one testbed client drawn uniformly from the pool (het_rates.py). In an 'on'
    event the leaf draws one factor u ~ Beta with mean 1 and intra-event correlation rho (as the model's Beta, FLAG) and
    client c misses with probability min(1, m_c u); off: c alarms with probability f_c; NA with probability na_c."""
    import numpy as np
    pool = json.loads((HERE / "nprc" / (f"het-rates-{POOL}.json" if POOL else "het-rates.json")).read_text())
    rng = np.random.default_rng([cost1000.SEED, 20261122])
    clients = [f"c{i:04d}" for i in range(cost1000.N)]
    pick = rng.integers(0, len(pool), cost1000.N)
    mc = {c: pool[j]["m"] for c, j in zip(clients, pick)}
    fc = {c: pool[j]["f"] for c, j in zip(clients, pick)}
    nc = {c: pool[j]["na"] for c, j in zip(clients, pick)}
    leaves, i = {}, 0
    for j, sz in enumerate(cost1000.SIZES):
        leaves[f"L{j}"] = clients[i:i + sz]
        i += sz
    mbar = float(np.mean(list(mc.values()))) or 1e-3
    events = []
    while len(events) < step3.EVENTS:
        up = rng.random() < step3.P_UP
        on = {n: up or rng.random() < step3.PI_LEAF for n in leaves}
        if not any(on.values()):
            continue
        ones, nas = [], {}
        for n, mem in leaves.items():
            u = 1.0
            if on[n] and rho > 0:
                u = rng.beta((1 - mbar) * (1 - rho) / rho, mbar * (1 - rho) / rho)
                u = (1 - u) / mbar          # leaf-level miss multiplier, mean 1
            for c in mem:
                if rng.random() < nc[c]:
                    nas[c] = "in-alarm"
                elif rng.random() < ((1 - min(1.0, mc[c] * u)) if on[n] else fc[c]):
                    ones.append(c)
        hot = sorted([n for n, o in on.items() if o] + (["up"] if up else []))
        events.append({"ones": ones, "na": nas, "hot": hot, "close": float(len(events))})
    ts = {n: {"members": frozenset(v), "level": "leaf"} for n, v in leaves.items()}
    ts["up"] = {"members": frozenset(clients), "level": "up"}
    return clients, ts, events


def tag():
    return ("" if RHO is None else f"-rho{RHO:g}") + ("-het" if HET else "") + (f"-{POOL}" if POOL else "")


def run(which):
    import step12
    clients, truth, events = synth()
    out = HERE / f"synth-groups-{which}{tag()}.jsonl"
    with out.open("w") as fh:
        if which == "sets":
            import candidates
            t = time.process_time()
            G = candidates.run("SETS@E1-0.5", events, clients)
            cpu = time.process_time() - t
            for i, g in enumerate(G, 1):
                rec = {"event": i, "groups": len(g), "cpu_total_s": cpu if i == len(G) else None}
                if i in MARKS:
                    rec["members"] = [sorted(x) for x in g]
                fh.write(json.dumps(rec) + "\n")
            return
        found = {}
        leafsets = {n: frozenset(v["members"]) for n, v in truth.items() if v["level"] == "leaf"}
        if which.startswith("npr-c"):
            sys.path.insert(0, str(HERE / "nprc"))
            import nprc
            rd = nprc.Reader(clients, refresh="fixed" if which == "npr-c-fixed" else "doubling",
                             ebh=which == "npr-c-ebh")
        elif which == "npr-b":
            import npr_b_incr as I
            rd = I.ReaderBIncr(clients)
        else:
            import npr_var
            rd = npr_var.make("A-m0.20-f0.05", clients)
        tot_cpu = 0.0
        for i, e in enumerate(events, 1):
            t = time.process_time()
            rd.add(step12.matrix_col(e, clients))
            g = rd.read((ALPHA,))["groups"][ALPHA]
            cpu = time.process_time() - t
            rec = {"event": i, "cpu_s": cpu, "groups": len(g)}
            gs = {frozenset(x) for x in g}
            for n, m in leafsets.items():
                if n not in found and m in gs:
                    found[n] = i
            if i == UPTO:
                rec["leaf_found_at"] = {str(len(leafsets[n])): found.get(n) for n in leafsets}
            if i in MARKS:
                rec["members"] = [sorted(x) for x in g]
            fh.write(json.dumps(rec) + "\n")
            fh.flush()
            tot_cpu += cpu
            if tot_cpu > LIMIT_S:
                fh.write(json.dumps({"stopped_at_limit": i, "cpu_total_s": tot_cpu}) + "\n")
                break


def classify(G, leaves):
    """Each output group: whole leaf / proper part of one leaf / union of whole leaves / mixed (cuts a leaf)."""
    c = {"whole leaf": 0, "part of a leaf": 0, "union of whole leaves": 0, "mixed": 0}
    for g in G:
        hit = [n for n, m in leaves.items() if g & m]
        if len(hit) == 1:
            c["whole leaf" if g == leaves[hit[0]] else "part of a leaf"] += 1
        elif all(leaves[n] <= g for n in hit):
            c["union of whole leaves"] += 1
        else:
            c["mixed"] += 1
    return c


def report():
    global RHO, HET
    import importlib.util
    spec = importlib.util.spec_from_file_location("a4diag", NPRD / "a4-diag" / "diag.py")   # not NPRD/diag.py
    diag = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(diag)
    import factor_report as F
    L = ["# Groups on the synthetic 1000-client input, events 1-700 (2026-11-22)\n",
         __doc__.split("\n\n", 2)[2].strip() + "\n",
         "True structure: 5 leaves (10, 50, 100, 340, 500 clients) under one root. 'groups output' = every group the "
         "reader outputs (all nodes of its tree with >= 2 clients, as the frozen readers count them), not leaves. A tree "
         "that reproduces the truth has 9 nodes (5 leaves + root + 3 intermediate unions), of which 5 are leaves; the "
         "class columns below split each output into whole true leaf / proper part of one leaf (= a false split) / union "
         "of whole leaves (= a correct internal node) / mixed (cuts across leaves).\n",
         "rho 0 control: same model, same seed, intra-event correlation 0. It draws no Beta value, so the random stream "
         "and therefore the events differ from the rho 0.4 run; compare distributions, not event by event.\n"]
    curve = {}
    global POOL
    for RHO, HET, POOL in ((None, False, ""), (0.0, False, ""), (None, True, ""), (0.0, True, ""),
                           (None, True, "m2-comb"), (0.0, True, "m2-comb")):
        clients, truth, events = synth()
        leaves = {n: frozenset(v["members"]) for n, v in truth.items() if v["level"] == "leaf"}
        rl = ("rho 0.4 (measured on the testbed)" if RHO is None else "rho 0 (control)") + \
            (", per-client rates from the testbed (test d)" if HET and not POOL else "") + \
            (f", per-client rates from pool {POOL} (test d again, het2.py)" if POOL else "")
        for which in ("npr-c", "npr-c-fixed", "npr-c-ebh", "npr-b", "npr-a", "sets"):
            f = HERE / f"synth-groups-{which}{tag()}.jsonl"
            if not f.exists():
                L.append(f"## {which.upper()}, {rl}: not run\n")
                continue
            R = [json.loads(x) for x in f.read_text().splitlines() if x.strip()]
            stop = next((r for r in R if "stopped_at_limit" in r), None)
            R = [r for r in R if "event" in r]
            if stop:
                L.append(f"_{which.upper()}: stopped at the 1 h CPU limit after event {stop['stopped_at_limit']}._\n")
            curve[(which, tag())] = [r["groups"] for r in R]
            L.append(f"## {which.upper()}, {rl} ({len(R)} events)\n")
            L.append("| events | groups output | whole leaf / part of a leaf / union / mixed | pair precision | pair recall | "
                     "leaf F1 | fragments per true leaf (10 / 50 / 100 / 340 / 500) | CPU at this event s |")
            L.append("|---" * 8 + "|")
            frag_rows = []
            for r in R:
                if "members" not in r:
                    continue
                G = [frozenset(x) for x in r["members"]]
                P, _, small, _ = diag.pair_loop(clients, leaves, G, set())
                tp, fp, fn = P[0], P[1], P[2]
                prec = tp / (tp + fp) if tp + fp else float("nan")
                rec = tp / (tp + fn) if tp + fn else float("nan")
                lf1 = F.leaf_f1_groups(G, leaves)
                cl = classify(G, leaves)
                frags = {}
                for n, mem in leaves.items():
                    parts = {}
                    for c in mem:
                        parts.setdefault(small.get(c, ("none",)), []).append(c)
                    frags[n] = sorted((len(v) for k, v in parts.items() if k != ("none",)), reverse=True)
                    frags[n + "_none"] = len(parts.get(("none",), []))
                order = sorted(leaves, key=lambda z: len(leaves[z]))
                fr = " / ".join(f"{len(frags[n])}" for n in order)
                cpu = r.get("cpu_s")
                L.append(f"| {r['event']} | {r['groups']} | {' / '.join(str(v) for v in cl.values())} | {prec:.3f} | "
                         f"{rec:.3f} | {lf1:.3f} | {fr} | {'-' if cpu is None else round(cpu, 2)} |")
                frag_rows.append((r["event"], frags, order))
            L.append("")
            lf = R[-1].get("leaf_found_at")
            if lf:
                L.append("Event at which each true leaf is first output as a group (size: event; None = not by 700): "
                         + ", ".join(f"{k}: {v}" for k, v in sorted(lf.items(), key=lambda z: int(z[0]))) + "\n")
            L.append("Fragment sizes per true leaf (smallest output group of each client; largest first; 'none' = in no "
                     "group):\n")
            for ev, frags, order in frag_rows:
                L.append(f"- event {ev}: " + "; ".join(
                    f"{len(leaves[n])}: {frags[n][:12]}{' ...' if len(frags[n]) > 12 else ''}, none {frags[n + '_none']}"
                    for n in order))
            L.append("")
    L.append("## Number of groups output against events (where each reader starts to over-split)\n")
    pts = (10, 20, 30, 50, 75, 100, 150, 200, 300, 400, 500, 600, 700)
    L.append("| reader | " + " | ".join(str(p) for p in pts) + " | first event with > 9 groups |")
    L.append("|---" * (len(pts) + 2) + "|")
    for (w, t), g in sorted(curve.items()):
        first = next((i + 1 for i, v in enumerate(g) if v > 9), None)
        L.append(f"| {w}{t or ' (rho 0.4)'} | " + " | ".join(str(g[p - 1]) if p <= len(g) else "-" for p in pts) +
                 f" | {first or 'never'} |")
    L.append("")
    RHO, HET, POOL = None, False, ""
    clients, truth, events = synth()
    leaves = {n: frozenset(v["members"]) for n, v in truth.items() if v["level"] == "leaf"}
    ones = {c: 0 for c in clients}
    nas = {c: 0 for c in clients}
    f = HERE / "synth-groups-npr-b.jsonl"
    if f.exists():
        R = [json.loads(x) for x in f.read_text().splitlines() if x.strip() and '"members"' in x]
        last = R[-1]
        upto = last["event"]
        for e in events[:upto]:
            for c in e["ones"]:
                ones[c] += 1
            for c in e["na"]:
                nas[c] += 1
        G = [frozenset(x) for x in last["members"]]
        small = diag.pair_loop(clients, leaves, G, set())[2]
        L.append(f"## What distinguishes the fragments (NPR-B rho 0.4, event {upto})\n")
        L.append("The synthetic model gives clients no attribute besides their leaf: per event every client of an 'on' "
                 "leaf draws the same leaf-level probability, NA independently with the same share. So the only "
                 "per-client differences are the random counts. Per fragment (8 largest per leaf): clients, mean 1s and "
                 "mean NA over the events so far, against the leaf's mean.\n")
        L.append("| leaf | fragment size | mean 1s per client | mean NA per client | leaf mean 1s / NA |")
        L.append("|---|---|---|---|---|")
        for n, mem in sorted(leaves.items(), key=lambda z: len(z[1])):
            parts = {}
            for c in mem:
                parts.setdefault(small.get(c, ("none",)), []).append(c)
            lo = np.mean([ones[c] for c in mem])
            ln = np.mean([nas[c] for c in mem])
            for k, v in sorted(parts.items(), key=lambda z: -len(z[1]))[:8]:
                L.append(f"| {len(mem)} | {len(v)}{' (none)' if k == ('none',) else ''} | "
                         f"{np.mean([ones[c] for c in v]):.1f} | {np.mean([nas[c] for c in v]):.1f} | {lo:.1f} / {ln:.1f} |")
        L.append("")
    (HERE / "synth-groups.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    if "--rho" in a:
        RHO = float(a[a.index("--rho") + 1])
    HET = "--het" in a or "--pool" in a
    if "--pool" in a:
        POOL = a[a.index("--pool") + 1]
    if a[:1] == ["run"]:
        run(a[1])
    elif a[:1] == ["report"]:
        report()
    else:
        print(__doc__)

"""D3 match / calm / report steps (called from d3.py). Scorer reports/dettab.py unchanged."""
from __future__ import annotations

import csv
import json
import math
import shutil
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

import d3 as D
import b3

HERE = D.HERE
DETPASS = D.P1.parent / "detpass-2026-11-21" / "rows" / "rows.jsonl"
BASE = {"D2-gcc": "GCC overuse detector (D2-gcc)", "D3-10ms-200ms": "fixed threshold 10 ms / 200 ms (D3)",
        "D4-rfc8382": "RFC 8382 bottleneck test (D4)", "D1-bw": "BBR bandwidth drop (D1-bw)"}
QS = ("pfifo", "codel", "pie", "fq_codel", "red")


def load_rows():
    R = {}
    for f in (HERE / "rows1.jsonl", HERE / "rows2.jsonl"):
        if not f.exists():
            continue
        for x in f.read_text().splitlines():
            if x.strip() and '"error"' not in x[:300]:
                r = json.loads(x)
                k = (r["campaign"], r["run"])
                R.setdefault(k, {"run": r["run"], "campaign": r["campaign"], "spans": {}, "noloss_before": {}})
                R[k]["spans"].update(r["spans"])
                R[k]["noloss_before"].update(r.get("noloss_before", {}))
    return R


def load_base(runs):
    out = {}
    with DETPASS.open() as fh:
        for line in fh:
            if line.strip() and '"error"' not in line[:300]:
                r = json.loads(line)
                if r["run"] in runs:
                    out[r["run"]] = {k: r["spans"].get(k, {}) for k in (*BASE, "v2-owd")}
    return out


def groups(r):
    return ["all", f"AQM {r['aqm']}", f"CC {'Copa' if 'copa' in r['run'] else 'BBR'}"]


def score_all(dets):
    """dets: list of names (variant names in rows, or baseline names). -> {(det, group): summary}"""
    import dettab as T
    R = load_rows()
    byrun = {r["run"]: r for r in R.values()}
    B = load_base(set(byrun))
    acc = {}
    chk = [0, 0]
    for r in b3.stepb_rows():
        x = byrun.get(r["run"])
        if x is None:
            continue
        sp = dict(x["spans"])
        sp.update(B.get(r["run"], {}))
        if "v2-owd" in sp and "frozen" in sp:
            chk[1] += 1
            chk[0] += all([list(v[:2]) for v in sp["frozen"].get(s, [])] == [list(v) for v in sp["v2-owd"].get(s, [])]
                          for s in set(sp["frozen"]) | set(sp["v2-owd"]))
        T.merge(acc, T.score_run(r, lambda d, s: None if (sp.get(d) or {}).get(s) is None else [tuple(v[:2]) for v in sp[d][s]],
                                 [d for d in dets if d in sp], groups(r)))
    return {k: T.summary(a) for k, a in acc.items()}, chk


def interp(levels, fa, target):
    """G multiple where FA(G) = target: linear in log FA between the two bracketing levels run. None if not bracketed."""
    pts = sorted((m, f) for m, f in zip(levels, fa) if f and f > 0)
    for (m0, f0), (m1, f1) in zip(pts, pts[1:]):
        if (f0 - target) * (f1 - target) <= 0 and f0 != f1:
            w = (math.log(target) - math.log(f0)) / (math.log(f1) - math.log(f0))
            return round(m0 + w * (m1 - m0), 4)
    return None


def cmd_match(_jobs):
    dets = ["frozen", "VA-H1", "VA-H2", "D2-gcc"] + [f"VB-H{h}-x{m:g}" for h in (1, 2) for m in D.MULTS]
    S, chk = score_all(dets)
    fa = {d: 60 * S[(d, "all")]["FA"] for d in dets if (d, "all") in S}
    out = {"fa": fa, "frozen_vs_detpass": chk, "levels": {}}
    for h in (1, 2):
        curve = [fa[f"VB-H{h}-x{m:g}"] for m in D.MULTS]
        for tag, target in (("a", fa["frozen"]), ("b", fa[f"VA-H{h}"]), ("gcc", fa["D2-gcc"])):
            m = interp(D.MULTS, curve, target)
            out["levels"][f"VB-H{h}-match-{tag}"] = {"h2": h == 2, "mult": m, "target_fa": target,
                                                     "note": "" if m else "not bracketed by the levels run"}
    (HERE / "match.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


# ------------------------------------------------------------------------------------------------ calm runs
def _calm(args):
    it, var = args
    import calm as C
    import det_eval as d
    import gt_score
    r2, s3 = C._setup()
    rd0 = C.resolve(it["path"])
    before = C.K.folder_state(rd0)
    rd, run, fl, view, tmp = C._prep(it, True)
    try:
        out = {}
        for s, df in fl.items():
            if s not in view:
                continue
            row = {"rate": run.topology["subscribers"][s]["rate_kbps"], "ctrl": s == "sub-ctrl",
                   "wall_s": max(0.0, run.duration - d.WARMUP_S - d.SHUTDOWN_S)}
            todo = {"frozen": (s3, r2.FROZEN_LABEL, 1.0)}
            todo.update({k: (D.module(h2), lab, m) for k, (h2, lab, m) in var.items()})
            for k, (M, lab, m) in todo.items():
                st = M.episodes(M.run_cusum(df, lab, m * D.G0, False), M.THETA_ON)[0]
                tl = gt_score.score(run, {s: view[s]}, {("x", s): st}, ("x",))["x"]
                row[k] = [sum(1 for x in st if x >= d.WARMUP_S), tl["fp"]]
            row["clear_s"] = tl["clear_s"]
            out[s] = row
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if C.K.folder_state(rd0) != before:
        raise RuntimeError(f"run folder changed: {rd0}")
    return {**{k: it[k] for k in ("run", "campaign", "src")}, "flows": out}


def calm_w(args):
    try:
        return _calm(args)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": args[0]["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def all_variants():
    mt = json.loads((HERE / "match.json").read_text()) if (HERE / "match.json").exists() else {"levels": {}}
    extra = {k: (v["h2"], v["mult"]) for k, v in mt["levels"].items() if v.get("mult")}
    return D.variants(extra)


def cmd_calm(jobs):
    import calm as C
    var = all_variants()
    its = C.items()
    with Pool(jobs, maxtasksperchild=4) as p, (HERE / "calm.jsonl").open("w") as fh:
        for i, r in enumerate(p.imap_unordered(calm_w, [(it, var) for it in its]), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(f"  {i}/{len(its)} {r['run']} {r.get('error', '')}", flush=True)


# ------------------------------------------------------------------------------------------------ report
def compare(a0, a1):
    same, shifts, gone, used = 0, [], [], set()
    for st, en in a0:
        hit = [i for i, b in enumerate(a1) if abs(b[0] - st) < 1e-9 and i not in used]
        if hit:
            same += 1
            used.add(hit[0])
            continue
        ov = [i for i, b in enumerate(a1) if i not in used and b[0] < en and b[1] > st]
        if ov:
            i = min(ov, key=lambda i: abs(a1[i][0] - st))
            used.add(i)
            shifts.append(a1[i][0] - st)
        else:
            gone.append(st)
    return same, shifts, gone, len(a1) - len(used)


def comparisons(names):
    import dettab as T
    R = {r["run"]: r for r in load_rows().values()}
    C = {n: defaultdict(lambda: {"same": 0, "shifts": [], "gone": 0, "new": 0, "gtl": 0, "gtq": 0, "n0": 0}) for n in names}
    for r in b3.stepb_rows():
        x = R.get(r["run"])
        if x is None:
            continue
        T.S.prep(r)
        gs = [g for g in groups(r) if not g.startswith("CC")]
        for n in names:
            for s, f in r["flows"].items():
                a0 = [v[:2] for v in x["spans"]["frozen"].get(s, [])]
                a1 = [v[:2] for v in x["spans"].get(n, {}).get(s, [])]
                same, sh, gone, new = compare(a0, a1)
                lg = lq = 0
                if gone:
                    st0 = [a for a, _ in a0 if a >= T.S.WARM]
                    st1 = [a for a, _ in a1 if a >= T.S.WARM]
                    ends = {}
                    for a, b in f["gtl"]:
                        ends[a] = max(b, ends.get(a, b))
                    for a, b in ends.items():
                        w = lambda z: a - T.S.PRE <= z <= min(b, a + T.S.POST)  # noqa: E731
                        if a >= T.S.WARM and any(map(w, st0)) and not any(map(w, st1)) and any(map(w, gone)):
                            lg += 1
                    for q in f["gtq"]:
                        if q["dir"] != "forward":
                            continue
                        lo, hi = q["t0"] - q["W"], q["t1"] + (q["d_obs"] or 0.0) + q["W"]
                        w = lambda z: lo <= z <= hi  # noqa: E731
                        if any(map(w, st0)) and not any(map(w, st1)) and any(map(w, gone)):
                            lq += 1
                for g in gs:
                    c = C[n][g]
                    c["n0"] += len(a0)
                    c["same"] += same
                    c["shifts"] += sh
                    c["gone"] += len(gone)
                    c["new"] += new
                    c["gtl"] += lg
                    c["gtq"] += lq
        for f in r["flows"].values():
            for k in ("_code", "_inep"):
                f.pop(k, None)
    return C


def f3(v, d=3):
    return "-" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.{d}f}"


def fms(v):
    return "-" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{1000 * v:.0f}"


HEAD = ["| detector | runs | G (× frozen) | precision (GT-Q) | GT-L onset R | alarm-on R | on at harm 600 | delay L_obs p50 / p90 ms | FA per flow-hour |",
        "|---|---|---|---|---|---|---|---|---|"]


def row(lab, m, mult):
    return (f"| {lab} | {m['runs']} | {mult} | {f3(m['P_Q'])} | {f3(m['R'])} | {f3(m['AON'])} | {f3(m['HARM'])} | "
            f"{fms(m['LOBS50'])} / {fms(m['LOBS90'])} | {f3(None if m['FA'] is None else 60 * m['FA'], 2)} |")


def cmd_report(_jobs):
    mt = json.loads((HERE / "match.json").read_text())
    lv = mt["levels"]
    var = all_variants()
    names = ["frozen", *var, *BASE]
    S, chk = score_all(names)
    lab = {"frozen": "frozen detector (F1+F2+F3+loss, hold H1)"}
    for k, (h2, _l, m) in var.items():
        if k.startswith("VA"):
            lab[k] = f"V-A F1+F2+loss, {k[-2:]}"
        elif "match" in k:
            tag = k.split("-")[-1]
            lab[k] = f"V-B F1+F2, H{2 if h2 else 1}, matched ({'a: FA of frozen' if tag == 'a' else 'b: FA of V-A' if tag == 'b' else 'FA of GCC'})"
        else:
            lab[k] = f"V-B F1+F2, H{2 if h2 else 1}"
    lab.update(BASE)
    mult = lambda k: "1" if k == "frozen" or k in BASE else f"{var[k][2]:g}"  # noqa: E731
    csvrows = []
    for (d, g), m in S.items():
        csvrows.append({"detector": d, "label": lab.get(d, d), "group": g, "G_mult": mult(d) if d in lab else "",
                        **{k: (None if m[k] is None or (isinstance(m[k], float) and math.isnan(m[k])) else m[k])
                           for k in ("runs", "P_Q", "R", "AON", "HARM", "LOBS50", "LOBS90")},
                        "fa_per_flow_hour": None if m["FA"] is None else 60 * m["FA"]})
    with (HERE / "detector-tables.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(csvrows[0]))
        w.writeheader()
        w.writerows(csvrows)
    L = ["# D3: the detector without backlog growth F3, with and without loss (user note 2026-11-26 22:40)", "",
         "Replays on copies; frozen code and constants unchanged; nothing adopted; run folders unchanged (state compared). "
         "Scorer reports/dettab.py unchanged; FA per flow-hour = FA per minute of GT-L CLEAR time x 60. All values measured (M) "
         "unless marked. Frozen spans of this pass identical to the detector pass in "
         f"{chk[0]} of {chk[1]} runs. Raw numbers: detector-tables.csv, calm-tables.csv, comparisons.csv, grouping-onsets.csv.", ""]
    # 2. matched comparison
    L += ["## 2. Matched comparison (V-B levels interpolated, linear in log FA between the two levels run, then replayed "
          "exactly at that level)", "", *HEAD]
    for k in ("frozen", "VA-H1", "VA-H2", "D2-gcc"):
        if (k, "all") in S:
            L.append(row(lab[k], S[(k, "all")], mult(k)))
    for k in sorted(x for x in var if "match" in x):
        if (k, "all") in S:
            L.append(row(lab[k], S[(k, "all")], mult(k)))
    for k, v in lv.items():
        if not v.get("mult"):
            L.append(f"| {k} | - | - | not bracketed by the levels run (target FA {v['target_fa']:.2f}) | | | | | |")
    L.append("")
    fz = S[("frozen", "all")]
    for h in (1, 2):
        for tag, ref, rn in (("a", "frozen", "the frozen detector"), ("b", f"VA-H{h}", f"V-A (H{h})"), ("gcc", "D2-gcc", "GCC")):
            k = f"VB-H{h}-match-{tag}"
            if (k, "all") not in S:
                why = "not bracketed by the levels run" if not lv.get(k, {}).get("mult") else "level found but not replayed"
                L.append(f"- V-B H{h} at the FA of {rn}: no row ({why}).")
                continue
            a, b = S[(k, "all")], S[(ref, "all")]
            d50, d90 = 1000 * (a["LOBS50"] - b["LOBS50"]), 1000 * (a["LOBS90"] - b["LOBS90"])
            word = "faster" if d50 < 0 else "slower" if d50 > 0 else "equal"
            L.append(f"- At (nearly) equal false alarms ({rn} {60 * b['FA']:.2f}, V-B {60 * a['FA']:.2f} per flow-hour), V-B H{h} (G × {var[k][2]:g}) is **{word}** "
                     f"than {rn}: delay p50 {d50:+.0f} ms, p90 {d90:+.0f} ms; precision {a['P_Q'] - b['P_Q']:+.3f}, "
                     f"onset R {a['R'] - b['R']:+.3f}, on at harm {a['HARM'] - b['HARM']:+.3f}.")
    L += ["", "The matched levels come from interpolation, so the FA reached by the exact replay differs from the target "
          "(shown in each line). Where it differs by more than a few percent, the comparison is approximate.", ""]
    # 1. pooled
    L += ["## 1. Pooled over the 546 runs, every variant and hold version, with the baselines", "", *HEAD]
    for k in ["frozen", "VA-H1", "VA-H2", *[f"VB-H1-x{m:g}" for m in D.MULTS], *[f"VB-H2-x{m:g}" for m in D.MULTS],
              *sorted(x for x in var if "match" in x), *BASE]:
        if (k, "all") in S:
            L.append(row(lab[k] + (" (bracketing only)" if k.endswith(("x0.5", "x2")) else ""), S[(k, "all")], mult(k)))
    L += ["", "H1 = hold rule unchanged. H2 = without the drain-time clause z(F4) >= 1; in V-B also without the loss clause.", ""]
    # calm
    L += calm_tables(var, lab)
    # 3. per group
    L += ["## 3. Per queue type and congestion controller", ""]
    keep = ["frozen", "VA-H1", "VA-H2", "VB-H1-x1", "VB-H2-x1", *sorted(x for x in var if "match-a" in x or "match-b" in x), *BASE]
    for g in [f"AQM {q}" for q in QS] + ["CC BBR", "CC Copa"]:
        L += [f"### {g}", "", *HEAD]
        for k in keep:
            if (k, g) in S:
                L.append(row(lab[k], S[(k, g)], mult(k)))
        L.append("")
    # 4. comparisons
    cmpn = ["VA-H1", "VA-H2", "VB-H1-x1", "VB-H2-x1", *sorted(x for x in var if x.endswith("match-a"))]
    C = comparisons(cmpn)
    L += ["## 4. Alarms against the frozen detector", "",
          "| variant | group | frozen alarms | identical | earlier | later | disappear | appear | shift p50 / p90 ms | "
          "GT-L episodes losing their only alarm | GT-Q episodes losing their only alarm |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    crow = []
    for n in cmpn:
        for g in ["all"] + [f"AQM {q}" for q in QS]:
            c = C[n].get(g)
            if not c:
                continue
            sh = np.abs(c["shifts"]) * 1000 if c["shifts"] else np.array([])
            e = sum(1 for x in c["shifts"] if x < 0)
            lt = sum(1 for x in c["shifts"] if x > 0)
            p = f"{np.percentile(sh, 50):.0f} / {np.percentile(sh, 90):.0f}" if len(sh) else "-"
            L.append(f"| {lab[n]} | {g} | {c['n0']} | {c['same']} | {e} | {lt} | {c['gone']} | {c['new']} | {p} | {c['gtl']} | {c['gtq']} |")
            crow.append({"variant": n, "group": g, "frozen_alarms": c["n0"], "identical": c["same"], "earlier": e, "later": lt,
                         "disappear": c["gone"], "appear": c["new"], "shift_p50_ms": np.percentile(sh, 50) if len(sh) else None,
                         "shift_p90_ms": np.percentile(sh, 90) if len(sh) else None, "gtl_lost_only": c["gtl"], "gtq_lost_only": c["gtq"]})
    with (HERE / "comparisons.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(crow[0]))
        w.writeheader()
        w.writerows(crow)
    L.append("")
    # 5. frozen alarms before any loss
    R = load_rows()
    aqm = {r["run"]: r["aqm"] for r in b3.stepb_rows()}
    nb = defaultdict(lambda: [0, 0])
    for x in R.values():
        q = aqm.get(x["run"])
        if q is None:
            continue
        for s, (n, k) in x["noloss_before"].items():
            for g in ("all", f"AQM {q}"):
                nb[g][0] += n
                nb[g][1] += k
    L += ["## 5. Frozen detector: alarms that turned on before the sender had seen any loss in that episode", "",
          "Per GT-L episode (one per flow and onset) with a frozen alarm start in dettab's window (onset - PRE .. min(end, "
          "onset + POST)): no newly_lost in the flow's ticks between the onset and that alarm.", "",
          "| group | GT-L episodes with an alarm | alarm before any loss | share |", "|---|---|---|---|"]
    for g in ["all"] + [f"AQM {q}" for q in QS]:
        n, k = nb[g]
        if n:
            L.append(f"| {g} | {n} | {k} | {k / n:.3f} |")
    L.append("")
    # 6. grouping onsets
    L += grouping_table(R, var, lab)
    L += [open(HERE / "cost.md").read() if (HERE / "cost.md").exists() else ""]
    L += [open(HERE / "notes.md").read() if (HERE / "notes.md").exists() else ""]
    (HERE / "REPORT.md").write_text("\n".join(L) + "\n")
    print("report written")


def calm_tables(var, lab):
    f = HERE / "calm.jsonl"
    if not f.exists():
        return ["## Calm runs: not computed", ""]
    R = [json.loads(x) for x in f.read_text().splitlines() if x.strip() and '"error"' not in x[:300]]
    errs = sum(1 for x in f.read_text().splitlines() if '"error"' in x[:300])
    keys = ["frozen", "VA-H1", "VA-H2", *[f"VB-H{h}-x{m:g}" for h in (1, 2) for m in D.MULTS], *sorted(x for x in var if "match" in x)]
    sets = [("emulation, all calm flows", lambda r, x: r["src"] == "emulation")]
    sets += [(f"emulation {b} kb/s", lambda r, x, b=b: r["src"] == "emulation" and not x["ctrl"] and x["rate"] == b) for b in (500, 1000, 2500, 5000)]
    sets += [("simulation QUIC, all calm flows", lambda r, x: r["src"] != "emulation")]
    L = [f"## 1b. Calm runs (92 emulation + 17 simulation; {errs} errors): alarms / alarms per wall flow-h / FA per CLEAR flow-h", ""]
    head = "| detector | " + " | ".join(n for n, _ in sets) + " |"
    L += [head, "|---|" + "---|" * len(sets)]
    out = []
    for k in keys:
        cells = []
        for n, sel in sets:
            w = c = a = fa = 0.0
            for r in R:
                for s, x in r["flows"].items():
                    if sel(r, x) and k in x:
                        w += x["wall_s"]
                        c += x["clear_s"]
                        a += x[k][0]
                        fa += x[k][1]
            cells.append(f"{a:.0f} / {a / (w / 3600):.2f} / {fa / (c / 3600):.2f}" if w and c else "-")
            out.append({"detector": k, "label": lab.get(k, k), "G_mult": var[k][2] if k in var else 1.0, "set": n, "alarms": a,
                        "fa_in_clear": fa, "wall_h": w / 3600, "clear_h": c / 3600,
                        "alarms_per_wall_h": a / (w / 3600) if w else None, "fa_per_clear_h": fa / (c / 3600) if c else None})
        lvl = f", G × {var[k][2]:g}" if k in var and k.startswith("VB") else ""
        L.append(f"| {lab.get(k, k)}{lvl} | " + " | ".join(cells) + " |")
    wh = {n: sum(x["wall_s"] for r in R for x in r["flows"].values() if sel(r, x)) / 3600 for n, sel in sets}
    L += ["", "Wall flow-hours: " + ", ".join(f"{n} {v:.2f}" for n, v in wh.items()) + ".", ""]
    with (HERE / "calm-tables.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    return L


def grouping_table(R, var, lab):
    grp = json.loads((HERE / "grouping-runs.json").read_text())
    names = ["VA-H1", "VA-H2", "VB-H1-x1", "VB-H2-x1", *sorted(x for x in var if x.endswith("match-a"))]
    L = ["## 6. Grouping runs (184: dev 77, held-out 107): alarm onsets per run against the frozen detector", "",
         "Matching as section 4 by alarm start; 'onset moves' = matched alarm whose onset (last tick with g = 0 before the "
         "alarm, the time the grouping uses) differs. Mean / median per run; grouping tables NOT regenerated.", "",
         "| variant | set | runs | frozen alarms per run | identical start and onset per run | onset moves per run (mean / median) | "
         "disappear per run | appear per run |", "|---|---|---|---|---|---|---|---|"]
    out = []
    for n in names:
        for setname in ("dev", "heldout"):
            per = []
            for camp, run, sn in grp:
                if sn != setname or (camp, run) not in R:
                    continue
                x = R[(camp, run)]
                n0 = same = moved = gone = new = 0
                for s, a0 in x["spans"]["frozen"].items():
                    a1 = x["spans"].get(n, {}).get(s, [])
                    used = set()
                    for st, en, on in a0:
                        n0 += 1
                        ov = [i for i, b in enumerate(a1) if i not in used and b[0] < en and b[1] > st]
                        if not ov:
                            gone += 1
                            continue
                        i = min(ov, key=lambda i: abs(a1[i][0] - st))
                        used.add(i)
                        if abs(a1[i][2] - on) < 1e-9 and abs(a1[i][0] - st) < 1e-9:
                            same += 1
                        elif abs(a1[i][2] - on) >= 1e-9:
                            moved += 1
                    new += len(a1) - len(used)
                per.append((n0, same, moved, gone, new))
                out.append({"variant": n, "set": setname, "run": run, "frozen_alarms": n0, "identical": same, "onset_moved": moved,
                            "disappear": gone, "appear": new})
            if per:
                A = np.array(per, float)
                L.append(f"| {lab[n]} | {setname} | {len(per)} | {A[:, 0].mean():.1f} | {A[:, 1].mean():.1f} | "
                         f"{A[:, 2].mean():.1f} / {np.median(A[:, 2]):.0f} | {A[:, 3].mean():.2f} | {A[:, 4].mean():.2f} |")
    with (HERE / "grouping-onsets.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    return L + [""]

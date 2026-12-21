#!/usr/bin/env python3
"""B5 (user note 2026-11-26): client buffer offline. Harm truth (GT-H) and the frozen detector's lead time before
harm at player budgets 300 / 600 / 1000 ms on the 546 step-B runs.

    b5.py rows [--jobs N] [--budgets 300,600,1000]  -> B5/rows.jsonl (resume-safe)
    b5.py score                                     -> B5/summary-tables.md, B5/scores.json

Why offline is valid (checked in the code, B5/summary.md): --buffer_ms only feeds the client's playback model;
nothing the client sends depends on it, so the traffic is the same for any buffer value.
Rows: scripts/gtq.py run_truth (unchanged; GT-Q episodes and, per budget B, harmful_B / t_harm_B = the first frame
of the flow generated in the episode's collar whose last byte arrived later than t_gen + B, or never) computed in
memory, never written into a run folder (gtq.score is not called; folder state compared before / after). The
budgets are gtq.BUDGETS_MS, replaced in this process only when --budgets is given. Episodes are matched to the
step-B rows' GT-Q episodes by (flow, t0, t1).
Score: per budget, the step-B rows with only each GT-Q episode's harm / t_harm replaced by budget B, scored by
reports/dettab.py unchanged with the frozen detector's spans (detector pass rows): "on at harm (n)". Lead time
(gtq_score definition): t_harm_B - first alarm start in the episode's collar, over harmful episodes with an alarm
in the collar; "alarm before harm" = lead >= 0.
"""
from __future__ import annotations

import json
import math
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REP = ROOT / "reports"
sys.path[:0] = [str(REP), str(REP / "k5-contrib-2026-11-19"), str(REP / "detpass-2026-11-21")]
from runpath import run_dir  # noqa: E402
import k5_contrib as K  # noqa: E402  (sets sys.path for scripts)

STEPB = REP / "scoring-audit-2026-11-19" / "stepb" / "rows.jsonl"
DETPASS = REP / "detpass-2026-11-21" / "rows" / "rows.jsonl"
OUT = HERE / "rows.jsonl"
BUDGETS: tuple[int, ...] = (300, 600, 1000)


def _worker(rd: Path) -> dict:
    import det_eval as d
    import gtq
    gtq.BUDGETS_MS = BUDGETS
    t0 = time.time()
    before = K.folder_state(rd)
    ok, why = gtq.validity(rd)
    out = {"run": rd.name, "campaign": rd.parent.name, "budgets": list(BUDGETS), "valid": ok, "why": why}
    if ok:
        eps, _gray, _par, misses = gtq.run_truth(d.Run(rd))
        out["episodes"] = [{"flow": e["flow"], "t0": float(e["t0"]), "t1": float(e["t1"]),
                            **{f"h{b}": int(bool(e.get(f"harmful_{b}"))) for b in BUDGETS},
                            **{f"t{b}": (None if e.get(f"t_harm_{b}") in (None, "") or not e.get(f"harmful_{b}")
                                         else float(e[f"t_harm_{b}"])) for b in BUDGETS}}
                           for e in eps if e["direction"] == "forward"]
        out["misses"] = [{k: (float(v) if isinstance(v, (np.floating, np.integer)) else v) for k, v in m.items()}
                         for m in misses]
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    out["cpu_s"] = round(time.time() - t0, 1)
    out["run_folder_unchanged"] = True
    return out


def worker(rd):
    try:
        return _worker(rd)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": rd.name, "campaign": rd.parent.name, "error": repr(ex), "tb": traceback.format_exc()[-2500:]}


def stepb_rows():
    with STEPB.open() as fh:
        for line in fh:
            if line.strip():
                r = json.loads(line)
                if "error" not in r:
                    yield r


def cmd_rows(argv):
    global BUDGETS
    if "--budgets" in argv:
        BUDGETS = tuple(int(x) for x in argv[argv.index("--budgets") + 1].split(","))
    jobs = int(argv[argv.index("--jobs") + 1]) if "--jobs" in argv else 1
    done = set()
    if OUT.exists():
        good = [x for x in OUT.read_text().splitlines() if x.strip() and '"error"' not in x[:300]]
        done = {json.loads(x)["run"] for x in good}
        OUT.write_text("".join(x + "\n" for x in good))
    todo = [run_dir(r["campaign"], r["run"]) for r in stepb_rows() if r["run"] not in done]
    print(f"{len(todo)} runs to do ({len(done)} done), budgets {BUDGETS}", flush=True)
    with OUT.open("a") as fh, Pool(jobs, maxtasksperchild=4, initializer=_set_budgets, initargs=(BUDGETS,)) as p:
        for i, r in enumerate(p.imap_unordered(worker, todo), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(f"  {i}/{len(todo)} {r['run']} {r.get('cpu_s', r.get('error'))}", flush=True)


def _set_budgets(b):
    global BUDGETS
    BUDGETS = b


def cmd_score():
    import dettab as T
    from det_score import groups
    R = {}
    for x in OUT.read_text().splitlines():
        if x.strip() and '"error"' not in x[:300]:
            r = json.loads(x)
            R[r["run"]] = r
    budgets = tuple(next(iter(R.values()))["budgets"])
    spans = {}
    with DETPASS.open() as fh:
        for line in fh:
            if line.strip() and '"error"' not in line[:300]:
                r = json.loads(line)
                spans[r["run"]] = r["spans"]["v2-owd"]
    acc = {b: {} for b in budgets}
    lead = {b: [] for b in budgets}
    nharm = {b: 0 for b in budgets}
    chk = {"step-B episodes": 0, "matched": 0, "harm600 same": 0, "t_harm600 same": 0, "runs": 0, "invalid": 0}
    outside = {b: [0, 0] for b in budgets}   # frames, misses outside every episode collar
    for r in stepb_rows():
        x = R.get(r["run"])
        if x is None or r["run"] not in spans:
            continue
        chk["runs"] += 1
        if not x["valid"]:
            chk["invalid"] += 1
            continue
        key = {(e["flow"], round(e["t0"], 6), round(e["t1"], 6)): e for e in x["episodes"]}
        for m in x["misses"]:
            if int(m["budget_ms"]) in outside and m["flow"] in r["flows"]:
                outside[int(m["budget_ms"])][0] += int(m["frames"])
                outside[int(m["budget_ms"])][1] += int(m["misses_outside"])
        sp = spans[r["run"]]
        for b in budgets:
            rb = json.loads(json.dumps(r))
            for s, f in rb["flows"].items():
                for q in f["gtq"]:
                    e = key.get((s, round(q["t0"], 6), round(q["t1"], 6)))
                    if b == budgets[0]:
                        chk["step-B episodes"] += 1
                        if e is not None:
                            chk["matched"] += 1
                            chk["harm600 same"] += int(bool(e.get("h600")) == bool(q["harm"])) if "h600" in e else 0
                            chk["t_harm600 same"] += int(e.get("t600") == q["t_harm"] or (
                                e.get("t600") is not None and q["t_harm"] is not None and abs(e["t600"] - q["t_harm"]) < 1e-6))
                    q["harm"] = bool(e and e[f"h{b}"])
                    q["t_harm"] = e[f"t{b}"] if q["harm"] else None
                    if q["harm"] and q["dir"] == "forward":
                        nharm[b] += 1
                        lo = q["t0"] - q["W"]
                        hi = q["t1"] + (q["d_obs"] or 0.0) + q["W"]
                        st = sorted(a for a, _ in sp.get(s, []) if lo <= a <= hi and a >= T.S.WARM)
                        if st:
                            lead[b].append(q["t_harm"] - st[0])
            T.merge(acc[b], T.score_run(rb, lambda det, s: None if sp.get(s) is None else [tuple(v) for v in sp[s]],
                                        ["v2-owd"], groups(r)))
    res, L = {}, ["## Check against step B (budget 600)\n", "| " + " | ".join(chk) + " |", "|---" * len(chk) + "|",
                  "| " + " | ".join(str(v) for v in chk.values()) + " |", "",
                  "## Harm truth and lead time per budget (frozen detector v2-owd, all 546-list runs with a valid GT-Q)\n",
                  "| budget ms | harmful GT-Q episodes | alarm on at harm (dettab) | harmful episodes with an alarm in the collar | "
                  "alarm before harm | lead p10 / p50 / p90 ms | frames missing the budget outside every episode |",
                  "|---|---|---|---|---|---|---|"]
    for b in budgets:
        m = T.summary(acc[b][("v2-owd", "all")])
        v = np.array(lead[b])
        res[b] = {"harmful": nharm[b], "HARM": m["HARM"], "hn": m["hn"], "detected": len(v),
                  "before": float((v >= 0).mean()) if len(v) else math.nan,
                  "lead_ms": [float(np.percentile(v, q) * 1e3) for q in (10, 50, 90)] if len(v) else [],
                  "outside": outside[b]}
        L.append(f"| {b} | {nharm[b]} | {T.fmt(m['HARM'])} ({int(m['hn'] or 0)}) | {len(v)} | "
                 f"{res[b]['before']:.3f} | " + " / ".join(f"{q:.0f}" for q in res[b]["lead_ms"]) +
                 f" | {outside[b][1]} of {outside[b][0]} ({outside[b][1] / max(1, outside[b][0]):.2%}) |")
    L += ["", "## Frozen-detector table per budget (dettab; only the harm columns change with the budget)\n"]
    for b in budgets:
        L += [f"### budget {b} ms", ""] + T.table(acc[b], ["v2-owd"], "all") + [""]
    (HERE / "scores.json").write_text(json.dumps(res, indent=1, default=float))
    (HERE / "summary-tables.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    {"rows": lambda: cmd_rows(a), "score": cmd_score}.get(a[0] if a else "", lambda: print(__doc__))()

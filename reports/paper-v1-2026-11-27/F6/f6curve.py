#!/usr/bin/env python3
"""FREEZE-6 item 4: level curve n = 3, 4, 5, 6, 7, 8, 10, 12 (G = 12 n), fixed 33 ms interval. Read only on run folders.

    f6curve.py spans [--jobs N]          main-list runs (539)                          -> F6/curve-rows.jsonl
    f6curve.py score [--jobs N]          paper_score on those spans (no shifts)          -> scratchpad f6/curve-score.jsonl
    f6curve.py build LVL [--jobs N]      grouping event lists, 77 + 107 runs (all 30 fps: tick = frame interval), C/cbuild
                                         chain with shadow_v3.episodes(run, g_ref = 12 n) -> F6/build-LVL.jsonl, scratchpad
                                         d4-cache-LVL (n5 / n6 exist from D4 and are reused)
    f6curve.py group [--jobs N]          frozen grouping v2 on every level's lists, plan-rule own events -> scratchpad
                                         f6/group-curve.jsonl
    f6curve.py table                     -> F6/level-curve.csv, F6/level-curve.md
"""
from __future__ import annotations

import csv
import json
import shutil
import sys
import tempfile
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(HERE), str(P1 / "D4")]
import f6pass as F  # noqa: E402

NS = (3, 4, 5, 6, 7, 8, 10, 12)
LV = {f"n{n}": 12.0 * n for n in NS}


def main_items():
    import b3
    keep = set()
    for x in open(b3.STEPB):
        if x.strip() and '"error"' not in x[:300]:
            h = json.loads(x[:x.index(', "duration"')] + "}")
            keep.add((h["campaign"], h["run"]))
    return [rd for rd in F.items() if (rd.parent.name, rd.name) in keep]


def _span(rd):
    import det_eval as d
    import k5_contrib as K
    import r2
    import shadow_v2_step3 as s3
    import shadow_v3 as V
    before = K.folder_state(rd)
    F.B.b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=F.B.b3.TMP_ROOT))
    try:
        F.B.b3.patch_ticks(tmp)
        r2._setup()
        V.setup()
        run = d.Run(rd)
        fl, how = F.tick_frames(run, tmp)
        sp = {lv: {s: F.B.triples(s3.run_cusum(df, V.LABEL, G, False), run.duration) for s, df in fl.items()} for lv, G in LV.items()}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError("run folder changed")
    return {"run": rd.name, "campaign": rd.parent.name, "ticks": how, "spans": json.loads(json.dumps(sp))}


def span_w(rd):
    try:
        return _span(rd)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": rd.name, "campaign": rd.parent.name, "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def score(jobs):
    import paper_score as PS
    dets = tuple(f"c:{lv}" for lv in LV)

    def spans():
        S = {}
        for x in open(HERE / "curve-rows.jsonl"):
            if x.strip() and '"error"' not in x[:300]:
                r = json.loads(x)
                S[(r["campaign"], r["run"])] = {f"c:{k}": v for k, v in r["spans"].items()}
        return S
    PS.spans = spans
    PS.MAIN = "none"
    PS.DETS = dets
    import b3
    keep = {(json.loads(x)["campaign"], json.loads(x)["run"]) for x in open(HERE / "curve-rows.jsonl") if '"error"' not in x[:300]}
    ls = [x for x in open(b3.STEPB) if x.strip() and '"error"' not in x[:300]
          and tuple(json.loads(x[:x.index(', "duration"')] + "}")[k] for k in ("campaign", "run")) in keep]
    out = PS.SCR / "curve-score.jsonl"
    PS.SCR.mkdir(parents=True, exist_ok=True)

    def init():
        PS.init()
        PS.X.LEVELS = ()                    # no shifted copies on the curve
        PS.X.BASES = dets
    with Pool(jobs, initializer=init, maxtasksperchild=40) as p, out.open("w") as fh:
        for k, r in enumerate(p.imap_unordered(PS.row_w, ls), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            if "error" in r or k % 25 == 0:
                print(k, r["run"], r.get("error", ""), flush=True)


def build(lvl, jobs):
    import d4build as DB
    DB.LEVELS[lvl] = LV[lvl]
    out = HERE / f"build-{lvl}.jsonl"
    (DB.SCR / f"d4-cache-{lvl}").mkdir(parents=True, exist_ok=True)
    its = [i for i in DB.CB.items() if i[1] in ("emulation", "emulation, held-out")]
    done = {json.loads(x)["run"] for x in out.read_text().splitlines() if x.strip() and '"error"' not in x[:300]} if out.exists() else set()
    its = [i for i in its if i[2] not in done]
    print(len(its), "runs", flush=True)

    def init(lv):
        DB.LEVELS[lv] = LV[lv]
        DB.init(lv)
    with Pool(jobs, initializer=init, initargs=(lvl,), maxtasksperchild=2) as p, out.open("a") as fh:
        for i, res in enumerate(p.imap_unordered(DB.one, its), 1):
            for x in res:
                fh.write(json.dumps(x, default=float) + "\n")
            fh.flush()
            print(f"  {i}/{len(its)} {res[0]['run']} {res[0].get('error', '')}", flush=True)


def group(jobs):
    import d4group as DG
    DG.BUILDS = {lv: (P1 / "D4" / f"build-{lv}.jsonl" if lv in ("n5", "n6") else HERE / f"build-{lv}.jsonl") for lv in LV}
    DG.SCR = DG.SCR.parent / "f6"
    its = [i for i in DG.items() if i[1][0] in ("emulation", "emulation, held-out")]
    print(len(its), "event lists", flush=True)
    with Pool(jobs, maxtasksperchild=10) as p, (DG.SCR / "group-curve.jsonl").open("w") as fh:
        for k, r in enumerate(p.imap_unordered(DG.one_w, its), 1):
            fh.write(json.dumps(r, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)) + "\n")
            fh.flush()
            if "error" in r or k % 50 == 0:
                print(k, r["level"], r["run"], r.get("error", ""), flush=True)


def table():
    import d4report3 as R3
    sys.path[:0] = [str(P1 / "C7"), str(P1 / "C8"), str(P1 / "C"), str(P1.parent / "npr-2026-11-17" / "incr" / "nprc"),
                    str(P1.parent / "npr-2026-11-17" / "incr"), str(P1.parent.parent / "scripts"), str(P1.parent)]
    import c7report as R7
    S = [json.loads(x) for x in open(Path(R3.SCR.parent / "f6" / "curve-score.jsonl")) if x.strip()]
    bad = [r["run"] for r in S if "error" in r]
    S = [r for r in S if "error" not in r]
    Gr = [json.loads(x) for x in open(Path(R3.SCR.parent / "f6" / "group-curve.jsonl")) if x.strip()] if (R3.SCR.parent / "f6" / "group-curve.jsonl").exists() else []
    gbad = [r["run"] for r in Gr if "error" in r]
    Gr = [r for r in Gr if "error" not in r]
    base = {r["run"]: r for r in [json.loads(x) for x in open(R3.SCR.parent / "f6" / "rows.jsonl")] if "error" not in r}
    head = ["n", "G (code)", "h (paper)", "time of n intervals s", "runs", "P rule C", "P rule O", "GT1 P", "onset R", "alarm-on R", "delay p50 s", "delay p90 s",
            "FA rule C per CLEAR h", "FA rule O per h outside episodes", "on at harm (GT-L)", "grouping runs", "end F1 (plan rule)", "mean F1 (plan rule)", "events per minute"]
    out, L = [], [f"Level curve (detector v3, fixed 33 ms interval; main list, {len({(r['campaign'], r['run']) for r in S})} runs; errors {len(bad)}). "
                  f"Grouping: frozen grouping v2, own events by the plan rule, 77 + 107 runs pooled (errors {len(gbad)}). All flows (with sub-ctrl).", "",
                  "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for n in NS:
        lv = f"n{n}"
        y = R3.m(R3.agg(S, f"c:{lv}"))
        gs = [g for g in Gr if g["level"] == lv]
        e = mm = evm = None
        if gs:
            it = [({"events": g["events"], "leaves": g["leaves"]}, g["plan"]) for g in gs]
            e, mm = R7.fb_end_mean(it)
            evm = sum(g["events"] for g in gs) / (sum(g["duration"] for g in gs) / 60)
        row = [n, 12 * n, 3 * n, round(n * 0.033, 3), y["runs"], y["P_C"], y["P_O"], y["P_G1"], y["R"], y["AON"], y["D50"], y["D90"], y["FA_C"], y["FA_O"], y["H_L"],
               len(gs), e, mm, evm]
        out.append(row)
        L.append("| " + " | ".join(R3.f3(v) if isinstance(v, float) else str(v) for v in row) + " |")
    L += ["", "Baselines as single points (main list; no level): see F6/tables.md section 1 (GCC overuse detector, RFC 8382 bottleneck test, "
          "BBR bandwidth drop); their rows are appended to the CSV with n empty.", ""]
    for det, name in (("D2-gcc", "GCC overuse detector"), ("D4-rfc8382", "RFC 8382 bottleneck test"), ("D1-bw", "BBR bandwidth drop")):
        rs = [r for r in base.values() if any(det in f["det"] for f in r["flows"].values())]
        rs = [r for r in rs if (r["campaign"], r["run"]) in {(x["campaign"], x["run"]) for x in S}]
        y = R3.m(R3.agg(rs, det))
        out.append([name, "", "", "", y["runs"], y["P_C"], y["P_O"], y["P_G1"], y["R"], y["AON"], y["D50"], y["D90"], y["FA_C"], y["FA_O"], y["H_L"], "", "", "", ""])
    with open(HERE / "level-curve.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(head)
        w.writerows(out)
    (HERE / "level-curve.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    if a[0] == "spans":
        its = main_items()
        print(len(its), "runs", flush=True)
        with Pool(jobs, maxtasksperchild=4) as p, (HERE / "curve-rows.jsonl").open("w") as fh:
            for i, r in enumerate(p.imap_unordered(span_w, its), 1):
                fh.write(json.dumps(r, default=float) + "\n")
                fh.flush()
                if "error" in r or i % 25 == 0:
                    print(f"  {i}/{len(its)} {r['run']} {r.get('error', '')}", flush=True)
    elif a[0] == "score":
        score(jobs)
    elif a[0] == "build":
        build(a[1], jobs)
    elif a[0] == "group":
        group(jobs)
    elif a[0] == "table":
        table()

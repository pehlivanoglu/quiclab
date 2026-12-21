#!/usr/bin/env python3
"""FlowBot stage 1 as a detector in the new form (user note 2026-12-01): R/rnew.py's rule and measures, unchanged
(rnew._run / measures imported; nothing of rnew is edited), with FlowBot's stage-1 spans as the detectors. Read only on
run folders (rnew._run checks the folder state).

Detectors (4): classifier x timing.
  classifier  rel = released random_forest_93_92.pkl (test pass fi02, else the stage-1-only pass fi02-s1),
              fbr = retrained fbr-work/bin_cls/random_forest.pkl (test pass fbr, else fbr-s1); the stage-1-only pass
              gives the same stage 1 as the full pass (4 of 4 checked: 2 runs x 2 classifiers, identical)
  timing      start = FB/fb_score.py's rule: consecutive flagged 1.5 s windows joined, span [t_first, t_last + 1.5]
                      (t = window start; the span is the interval the decisions describe, available only after it ends)
              end   = causal, the RFC 8382 row's rule (r2.runs_cross): the alarm at the END of the first flagged window,
                      off at the end of the first following window that is not flagged (the decision holds until the
                      next decision replaces it): span [t_first + 1.5, t_last + 3.0]; when the last flagged window is
                      the run's last window, the span ends at the end of that window (t_last + 1.5)
              Windows: 1.5 s, stride 1.5 s, no overlap (FB/fb_driver.py INTERVAL; every window holds every flow).
List: R/lists-final.csv, D == True (946 runs, 402 configurations); runs without stage-1 output are left out and counted.
Comparison rows (ours, RFC 8382 test) are read from rnew's own flows.jsonl on the same runs (not re-scored).

    <quiclab venv> fbnew.py score [--jobs N] [--only K]   -> ROOT/fbr/rnew-fb.jsonl (resume-safe)
    <quiclab venv> fbnew.py report                        -> FBR/fbnew.md
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path.insert(0, str(P1 / "R"))
import rnew as R  # noqa: E402

ROOT = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
R.OUT = ROOT
R.W.OUT = ROOT
DST = ROOT / "fbr" / "rnew-fb.jsonl"
TP = Path("/home/ubuntu/Research/Repos/multirelay/fbr-work/testpass")
SRC = {"rel": (TP / "fi02", TP / "fi02-s1"), "fbr": (TP / "fbr", TP / "fbr-s1")}   # full pass, else stage-1-only pass
FBD = (("fb:rel:start", "FlowBot stage 1, released, window start"), ("fb:rel:end", "FlowBot stage 1, released, window end"),
       ("fb:fbr:start", "FlowBot stage 1, retrained, window start"), ("fb:fbr:end", "FlowBot stage 1, retrained, window end"))
CMP = (("f6:n6", "Our detector"), ("D4-rfc8382", "RFC 8382 test"))


def stage1_spans(run, cls):
    """{client: {'start': [[a, b], ...], 'end': [...]}} from a test-pass json; None without output"""
    d = next((d for d in SRC[cls] if (d / f"{run}.json").exists()), None)
    if d is None:
        return None
    f = d / f"{run}.json"
    cl = (d / f"{run}.clients").read_text().split()
    st = json.loads(f.read_text())["stage1"]
    t_end = max(t for t, _ in st) + 1.5           # end of the run's last window (windows 1.5 s, stride 1.5 s, no overlap)
    runs = {}                                     # client -> [[t_first, t_last], ...] of consecutive flagged windows
    for t, flags in st:
        for fl, b in flags:
            r = runs.setdefault(cl[fl], [])
            if b:
                if r and abs(r[-1][1] + 1.5 - t) < 1e-6:
                    r[-1][1] = t
                else:
                    r.append([t, t])
    # end timing: on at the end of the first flagged window; off at the end of the first following window that is not
    # flagged (t_last + 3.0), as the RFC 8382 row (r2.runs_cross); no following window -> the end of the last window
    return {"start": {c: [[a, b + 1.5] for a, b in v] for c, v in runs.items()},
            "end": {c: [[a + 1.5, min(b + 3.0, t_end)] for a, b in v] for c, v in runs.items()}}


def fb_spans(keys):
    S = {}
    for camp, run in keys:
        d = {}
        for cls in SRC:
            sp = stage1_spans(run, cls)
            if sp is not None:
                for tim in ("start", "end"):
                    d[f"fb:{cls}:{tim}"] = sp[tim]
        if d:
            S[(camp, run)] = d
    return S


def _init(_kind):
    import d4score
    d4score.SCR = ROOT / "d4"
    R._LINES = R.stepb_lines()
    R._SP = fb_spans([(r["campaign"], r["run"]) for r in R.plist()])
    R._DETS = tuple(d for d, _n in FBD)


def have():
    return {(r["campaign"], r["run"]) for r in R.plist() if any((d / f"{r['run']}.json").exists() for d in SRC["rel"])}


def report():
    M = R.meta()
    rows = [r for r in R.jl(DST) if "error" not in r and (r["campaign"], r["run"]) in M]
    keys = {(r["campaign"], r["run"]) for r in rows}
    base = [r for r in R.jl(ROOT / "rnew" / "flows.jsonl") if "error" not in r and (r["campaign"], r["run"]) in keys]
    nev = sum(1 for r in rows if not r["fa_only"])
    allcfg = {R.cfg_of(k[1]) for k in M}
    G = [g for g in R.groups(M) if g[0] in ("all", "without slow rise")]
    L = ["# FlowBot stage 1 as a detector, new form (R/rnew.py rule and measures)", "",
         f"Runs: {len(rows)} of {len(M)} on the detection list (R/lists-final.csv, D == True) have stage-1 output and are scored "
         f"({nev} with a stimulus, {len(rows) - nev} false-alarm only; {len({R.cfg_of(k[1]) for k in keys})} of {len(allcfg)} "
         "configurations). Ours and the RFC 8382 test: rnew's flows.jsonl rows of the same runs. Way A (configuration = R/cfg.py "
         "cfg_of, repetitions and video flows summed, mean over configurations). Window [a - 0.5 s, b]; GT-H 0.6 s. "
         "Timing 'start' = FB/fb_score.py's rule (span from the start of the first flagged 1.5 s window); 'end' = the alarm at "
         "the end of the first flagged window (when the decision exists). Definitions: FBR/fbnew.py, R/rnew.py.", ""]
    hdr = ("| detector | group | cfg event / FA | P rule C | P rule O | alarm on | on <= 400 ms | on <= 600 ms | on <= 1000 ms | "
           "time to ON p50 / p90 ms | FA C (cfg) | FA O (cfg) | on at harm | already on | lead (b) >= 0.5 s | lead (b) >= 1 s |")
    L += [hdr, "|" + "---|" * 16]
    for src, dets in ((rows, FBD), (base, CMP)):
        for det, name in dets:
            for g, flt in G:
                o = R.measures(src, M, det, flt)
                if not o["cfg_ev"] and not o["cfg_fa"]:
                    continue
                dd = o["dist"] or {"at": {}, "Q50": None, "Q90": None}
                at = lambda x: R.f3(dd["at"].get(x)) if dd["at"] else "-"  # noqa: E731
                L.append(f"| {name} | {g} | {o['cfg_ev']} / {o['cfg_fa']} | {R.f3(o['P_C'])} | {R.f3(o['P_O'])} | {R.f3(o['AON'])} | "
                         f"{at(0.4)} | {at(0.6)} | {at(1.0)} | {R.ms(dd['Q50'])} / {R.ms(dd['Q90'])} | {R.fa(o['FA_C'])} | {R.fa(o['FA_O'])} | "
                         f"{R.f3(o['H0.6_hon'])} | {R.f3(o['H0.6_on0'])} | {R.f3(o['H0.6_l05b'])} | {R.f3(o['H0.6_l1b'])} |")
    L += ["", "FA C / FA O: value (configurations under the mean). 'already on' = share of harmful periods with the alarm already on "
          "at a - 0.5 s (GT-H 0.6 s).", ""]
    (HERE / "fbnew.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    only = int(a[a.index("--only") + 1]) if "--only" in a else 0
    if a[0] == "score":
        R._init = _init                           # rnew.pool's worker initialiser -> FlowBot spans and detectors
        dst = DST.with_name("rnew-fb-test.jsonl") if only else DST
        dst.parent.mkdir(parents=True, exist_ok=True)
        R.pool(R.run_w, R.items(only, have()), jobs, dst, "fb")
    elif a[0] == "report":
        if "--test" in a:
            DST = DST.with_name("rnew-fb-test.jsonl")
        report()

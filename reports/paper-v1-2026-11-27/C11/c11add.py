#!/usr/bin/env python3
"""C11 additions 1, 2, 4 (user note 2026-11-27): scenarios of the 'together' blocks, video usability, commit list.

    c11add.py -> ../C11b-together-scenarios-usability.md, C11/c11b-*.csv, C11/commit-list.txt, C11/commit-list-simulation.txt
"""
from __future__ import annotations

import csv
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
REP = HERE.parents[1]
ROOT = REP.parent
MD = P1 / "C11b-together-scenarios-usability.md"
FAM = {"L1": "fbload", "L2": "fbcross", "L3": "fblag", "L4": "fbscale", "L5": "fbcold", "N4": "hconc f100", "L9": "sbnsb", "GATE": "fbcold gate"}
SRC = {  # block -> (spec row, generator lines, cell lines, model)
    "L1": ("reports/v4-suite/spec.md:117, 190", "scripts/v4_suite.py:53 (FB_LEVELS), 461-468 (episodes), 480-483", "scripts/v4_suite.py:770",
           "FlowBot (Song et al., ICNP 2023) persistent-load scenario (spec item 4, line 12; T-PARk 'FlowBot-style', line 54)"),
    "L2": ("reports/v4-suite/spec.md:118, 191", "scripts/v4_suite.py:54 (CROSS_S), 461-468, 484-485", "scripts/v4_suite.py:771-772",
           "FlowBot cross-traffic-ratio scenario (spec line 12, 118)"),
    "L3": ("reports/v4-suite/spec.md:119, 192", "scripts/v4_suite.py:50 (LAG_*), 233-236 (access delays), 484-485", "scripts/v4_suite.py:773",
           "FlowBot RTT-heterogeneity scenario (spec line 12, 119)"),
    "L4": ("reports/v4-suite/spec.md:120, 193; T-PAR4x8 line 56", "scripts/v4_suite.py:484-485", "scripts/v4_suite.py:774-775",
           "FlowBot scale scenario (spec line 12, 120)"),
    "L5": ("reports/v4-suite/spec.md:102 (cold), 121, 194", "scripts/v4_suite.py:55-56 (COLD_*), 486-492", "scripts/v4_suite.py:776; gate run 862",
           "FlowBot's runs: 30 s with flows starting in the first 3 s (spec line 102)"),
    "L9": ("reports/v4-suite/spec.md:124, 198", "scripts/v4_suite.py:505-509", "scripts/v4_suite.py:782-784",
           "literature block (spec line 12 lists MPTCP-SBD); the SB / NSB naming follows MPTCP-SBD (Ferlin et al.) — G, the spec row names no paper"),
    "N4": ("reports/v4-suite/spec.md:128, 177", "scripts/v4_suite.py:69 (CONC_N, CONC_F), 541-551", "scripts/v4_suite.py:736",
           "own design ('share of concurrent events', spec item 5, line 13); not a literature block"),
}


def jl(f):
    return [json.loads(x) for x in Path(f).read_text().splitlines() if x.strip()]


def wcsv(name, rows):
    if not rows:
        return
    keys = []
    for r in rows:
        keys += [k for k in r if k not in keys]
    with open(HERE / name, "w", newline="") as fh:
        w = csv.DictWriter(fh, keys)
        w.writeheader()
        w.writerows(rows)


def pc(v, q):
    return float(np.percentile(v, q)) if v else None


def f(v, d=3):
    return "-" if v is None else f"{v:.{d}f}"


# ---------------------------------------------------------------- 1. scenarios
def scenarios(c):
    import yaml
    runs = json.loads((HERE / "runs.json").read_text())
    scope = {(r["campaign"], r["run"]): r for r in map(json.loads, (REP / "scope-2026-11-20" / "runs.jsonl").read_text().splitlines())}
    by = defaultdict(list)
    for x in runs:
        if x["valset"] == "excluded":
            continue
        by[x["block"]].append(x)
    L = ["## 1. The scenarios of the 57 'together' runs", "",
         "From the plans of the runs (v3-plan.json, v3-stimuli.csv via the scope file, topology.yaml; M) and the generator "
         "(scripts/v4_suite.py) and spec (reports/v4-suite/spec.md); file and line per block below. Every block uses "
         "**T-PARk** (spec 2.3, line 54): `pub -> r1 -> r2 -> {switch-1 .. switch-k} -> clients`, r1->r2 unshaped "
         "(1000 Mb/s, no AQM, no background), each leaf egress r2->switch-j a bottleneck with its own background; four "
         "clients per leaf with the low rendition set 500 / 1000 / 1000 / 2500 kb/s (T-PAR4x8: eight). u = the stimulus "
         "level (offered load over the leaf capacity during the stimulus). Warm-up 15 s, tail 10 s (v3_suite.py:54).", ""]
    hdr = ("| block | cells (varied) | queue types | runs | leaves x clients | u of every stimulus | first start s | "
           "stimulus length s | stimuli per leaf | calm between s | background | run length s | modelled on |")
    L += [hdr, "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for b in ("L5", "L1", "L2", "L3", "L4", "L9", "N4"):
        xs = by.get(b, [])
        if not xs:
            continue
        us, st0, ds, nst, calms, durs, bgs, lc, aq, cells = Counter(), [], Counter(), [], [], [], Counter(), Counter(), Counter(), Counter()
        for x in xs:
            rd = Path(x["path"])
            plan = json.loads((rd / "v3-plan.json").read_text())
            topo = yaml.safe_load((rd / "topology.yaml").read_text())
            s = scope[(x["campaign"], x["run"])]
            stim = s["stimuli"]
            for w in stim:
                us[w["u"]] += 1
                ds[w["d"]] += 1
            st0.append(min(float(w["start"]) for w in stim))
            per_leaf = Counter(w["target"] for w in stim)
            nst.append(max(per_leaf.values()) if per_leaf else 0)
            eps = sorted((e["start"], e["end"]) for e in s["episodes"])
            calms += [round(eps[i + 1][0] - eps[i][1], 1) for i in range(len(eps) - 1)]
            durs.append(plan.get("duration_s"))
            bgs[plan.get("bg_mode")] += 1
            eg = {n: e for n, e in plan["egress"].items() if e.get("shaped", True) and n != "up"}
            lc[f"{len(eg)} x {sorted({len(e['clients']) for e in eg.values()})}"] += 1
            aq[plan.get("aqm")] += 1
            cells[x["cell"].replace("v4-", "")] += 1
        spec, gen, cl, model = SRC[b]
        cv = ", ".join(sorted({k.rsplit("-", 1)[0] for k in cells}))
        L.append(f"| {b} {FAM[b]} | {cv} | {', '.join(f'{k} ({v})' for k, v in sorted(aq.items()))} | {len(xs)} | "
                 f"{', '.join(lc)} | {', '.join(f'{k} ({v})' for k, v in sorted(us.items()))} | {min(st0):g}-{max(st0):g} | "
                 f"{', '.join(f'{k} ({v})' for k, v in sorted(ds.items()))} | {min(nst)}-{max(nst)} | "
                 f"{(f'{min(calms):g}-{max(calms):g}' if calms else '-')} | {', '.join(bgs)} | {min(durs):g}-{max(durs):g} | {model} |")
        c.append({"block": b, "family": FAM[b], "cells": cv, "runs": len(xs), "aqm": dict(aq), "leaves_clients": dict(lc), "u": dict(us),
                  "first_start_min": min(st0), "first_start_max": max(st0), "stim_len": dict(ds), "stimuli_per_leaf": [min(nst), max(nst)],
                  "calm": [min(calms), max(calms)] if calms else None, "bg": dict(bgs), "duration": [min(durs), max(durs)],
                  "spec": spec, "generator": gen, "cell_lines": cl, "model": model})
    L += ["", "Per block (M from the plans; definitions from the cited lines):", ""]
    txt = {
        "L5": "**fbcold** (L5, 20 runs + 1 gate run): four leaves; on every leaf a persistent surge at u = 1.2 is already on "
              "at t = 0 and lasts 30 s; the clients join at random times between 0.05 s and 3 s; the run lasts 45 s, no "
              "warm-up. Varied: queue type (PIE, CoDel), 10 seeds each. Background BG-BURSTY (PPBP, Hurst 0.8).",
        "L1": "**fbload** (L1, 6 runs): four leaves; 12 episodes of 30 s, each hitting all four leaves at once, 30 s calm "
              "between, first at 15 s; the level of each episode is drawn from {1.0, 1.1, 1.2, 1.5, 2.0, 2.5}, each "
              "twice, shuffled per seed. Varied: queue type (PIE, CoDel, pfifo), 2 seeds. Run 715 s.",
        "L2": "**fbcross** (L2, 15 runs + the superseded copy): four leaves; 8 episodes of 30 s at u = 1.1 on all leaves "
              "at once, 30 s calm, first at 15 s. Varied: the cross-traffic ratio x20 / x40 / x60 / x80 = the stream "
              "share s 0.8 / 0.6 / 0.4 / 0.2 of the leaf (v4_suite.py:54; more background, less video at higher x), "
              "queue type (PIE, CoDel), 2 seeds (x80 codel r2 from the re-run). Run 475 s.",
        "L3": "**fblag** (L3, 4 runs): as fbcross at the default point with u = 1.2; per leaf two clients at 10 ms one-way "
              "access delay and two drawn from U(50, 210) ms (seeded; v4_suite.py:233-236). Varied: queue type, 2 seeds.",
        "L4": "**fbscale** (L4, 6 runs): as fbcross at the default point with u = 1.2, on T-PAR2 (2 leaves), T-PAR6 "
              "(6 leaves) and T-PAR4x8 (4 leaves of 8 clients). Varied: the number of leaves / clients; PIE only, 2 seeds.",
        "L9": "**sbnsb, NSB variant** (L9, 3 runs; the SB variant is in scope): two leaves (T-PAR2); 18 surges from u "
              "{1.05, 1.15, 1.3} x d {2, 5, 10} s, each pair twice, shuffled, each hitting **both** leaves at once, gaps "
              "U(10, 15) s; the SB variant has the same plan and seed with the eight clients behind one link. pfifo, "
              "3 seeds. Background BG-MIX.",
        "N4": "**hconc f100** (N4, 3 runs; f000 / f025 / f050 are in scope): two leaves; 40 surges u {1.15, 1.3} x d {5, "
              "10} s, gaps U(10, 15) s; at f = 1.0 every surge hits both leaves at the same instant. pfifo, 3 seeds. "
              "Background BG-CBR.",
    }
    for b in ("L5", "L1", "L2", "L3", "L4", "L9", "N4"):
        if b in by:
            spec, gen, cl, model = SRC[b]
            L.append(f"- {txt[b]} Sources: spec {spec}; generator {gen}; cells {cl}. Modelled on: {model}.")
    L.append("")
    return L


# ---------------------------------------------------------------- 2. usability
def usability(c):
    R = [r for r in jl(HERE / "usable-rows.jsonl") if "error" not in r]
    groups = [("dev 77 (reference)", lambda r: r["set"] == "dev 77"), ("held-out 107 (reference)", lambda r: r["set"] == "held-out 107"),
              ("together 57, all", lambda r: r["set"] == "together")]
    for b in ("L5", "L1", "L2", "L3", "L4", "L9", "N4"):
        groups.append((f"together: {b} {FAM[b]}", lambda r, b=b: r["set"] == "together" and r["block"] == b))
    L = ["## 2. Is the video usable in these runs?", "",
         "Per run over the whole run [0, duration] (M; code C11/usable.py, run folders read only):",
         "- **queue on a leaf link**: share of run time with a GT1 standing-queue episode on a true leaf's own egress "
         "(truth/gt1.csv), averaged over leaves (mean; median / p90 over leaves); episode length = each GT1 episode on a "
         "leaf link (median / p90);",
         "- **alarm on**: share of run time detector v3's alarm is on, per client (mean; median); **onsets** = alarms per "
         "client per minute (median);",
         "- **late frames** (GT-H rule, scripts/gtq.py frame_table + deadline_misses unchanged): a frame is late when it is "
         "not completely received within 600 ms of its generation (sender head drops count; a never-received frame counts "
         "only if its deadline lies before the end of the client's log). Shares pooled over frames, whole run and inside "
         "congested time (a GT1 episode on any hop of the client's path); clients with > 1 / 5 / 20 % late frames over the "
         "whole run. No cut-off chosen.", "",
         "| data set | runs | clients | queue on leaf link: mean (median / p90 over leaves) | alarm on per client: mean (median) | "
         "onsets per client per min (median) | late frames, whole run | late frames, congested time | clients with > 1 / 5 / 20 % late | "
         "leaf-link episode length s med / p90 (n) |", "|---|---|---|---|---|---|---|---|---|---|"]
    for name, pred in groups:
        rs = [r for r in R if pred(r)]
        if not rs:
            continue
        ls = [v for r in rs for v in r["leaf_share"].values()]
        cl = [x for r in rs for x in r["clients"].values()]
        on = [x["alarm_on"] for x in cl if x["alarm_on"] is not None]
        os_ = [x["onsets_per_min"] for x in cl if x["onsets_per_min"] is not None]
        fr = [x for x in cl if x["frames"]]
        la = sum(x["late"] for x in fr) / max(1, sum(x["frames"] for x in fr))
        lc = sum(x["late_cong"] for x in fr) / max(1, sum(x["frames_cong"] for x in fr)) if sum(x["frames_cong"] for x in fr) else None
        sh = [x["late"] / x["frames"] for x in fr]
        th = [sum(1 for v in sh if v > t) / max(1, len(sh)) for t in (0.01, 0.05, 0.20)]
        ep = [v for r in rs for v in r["episode_len"]]
        few = " **(FEW RUNS)**" if len(rs) < 3 else ""
        L.append(f"| {name}{few} | {len(rs)} | {len(cl)} | {f(np.mean(ls) if ls else None)} ({f(pc(ls, 50))} / {f(pc(ls, 90))}) | "
                 f"{f(np.mean(on) if on else None)} ({f(pc(on, 50))}) | {f(pc(os_, 50), 2)} | {f(la)} | {f(lc)} | "
                 f"{' / '.join(f(t) for t in th)} | {f(pc(ep, 50), 1)} / {f(pc(ep, 90), 1)} ({len(ep)}) |")
        c.append({"data set": name, "runs": len(rs), "clients": len(cl), "leaf_queue_share_mean": float(np.mean(ls)) if ls else None,
                  "leaf_queue_share_med": pc(ls, 50), "leaf_queue_share_p90": pc(ls, 90), "alarm_on_mean": float(np.mean(on)) if on else None,
                  "alarm_on_med": pc(on, 50), "onsets_per_min_med": pc(os_, 50), "late_share_all": la, "late_share_cong": lc,
                  "clients_late_gt1pct": th[0], "clients_late_gt5pct": th[1], "clients_late_gt20pct": th[2],
                  "episode_len_med": pc(ep, 50), "episode_len_p90": pc(ep, 90), "episodes": len(ep)})
    nos = sum(1 for r in R if r["set"].startswith("together") and not r["has_spans"])
    L += ["", f"Runs without v3 spans (alarm columns left out for them): {nos}. All runs have GT1 and frame logs (M).", "",
          "Reading (M, no cut-off): the leaf links of the 'together' runs hold a standing queue about twice as long as in "
          "dev / held-out (0.41 against 0.18 / 0.20 of the run, up to 0.49 in fbcold). The whole-run share of late frames "
          "is **not** clearly higher: 0.163 against 0.127 / 0.156; inside congested time it is lower (0.381 against 0.473 / "
          "0.526). It differs a lot by block: fbload 0.298, fblag 0.321, hconc f100 0.274 and fbcold 0.212 are above the "
          "references, fbcross 0.097, fbscale 0.048 and sbnsb 0.073 below. The 600 ms budget is missed often in the "
          "reference sets too (over 90 % of their clients have > 1 % late frames), so this measure alone does not separate "
          "'unwatchable' runs from the in-scope runs; the queue share does. GT1 episodes on these leaf links are short "
          "(median 1.0 s) because the standing-queue rule ends an episode whenever the queue drains briefly under the "
          "30 s persistent load; their total time is the quantity to read, not their count.", ""]
    return L


# ---------------------------------------------------------------- 4. commit list
def commit_lists():
    md = (P1 / "C11-uncommitted-files.md").read_text().splitlines()
    files = [ln.split("`")[1] for ln in md if ln.startswith("- `")]
    (HERE / "commit-list.txt").write_text("\n".join(files) + "\n")
    st = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "--untracked-files=all", "--", "simulation"],
                        capture_output=True, text=True, check=True).stdout.splitlines()
    code = (".py", ".sh", ".cc", ".h", ".cpp", ".hpp", ".txt", ".cmake", ".patch", ".yaml", ".yml", ".toml")
    sim = []
    for ln in st:
        p = ln[3:]
        if p.endswith(code) and "__pycache__" not in p and "/runs/" not in p and "third_party" not in p:
            sim.append((ln[:2].strip(), p))
    (HERE / "commit-list-simulation.txt").write_text("\n".join(p for _, p in sim) + "\n")
    tp = [ln[3:] for ln in st if "third_party" in ln]
    L = ["## 4. Commit list", "",
         f"- `reports/paper-v1-2026-11-27/C11/commit-list.txt`: the {len(files)} files of C11-uncommitted-files.md, one path per "
         "line (relative to quiclab/).",
         "- Exact command (run in `quiclab/`; `-f` adds the ignored files under reports/ while the `reports/` line of "
         "`.gitignore` stays; it does not stage `.gitignore` or any other file):", "",
         "```", "git add -f --pathspec-from-file=reports/paper-v1-2026-11-27/C11/commit-list.txt", "```", "",
         "  Check before committing: `git diff --cached --stat` should list exactly these files.",
         f"- `reports/paper-v1-2026-11-27/C11/commit-list-simulation.txt`: {len(sim)} uncommitted code / config files under "
         "simulation/ from `git status --porcelain --untracked-files=all -- simulation` (M; read only), excluding run "
         f"outputs (`simulation/runs/`) and vendored third-party trees ({len(tp)} status lines under `third_party/`, not "
         "listed). This is git's view, not the simulation session's own list; it was not asked (it can confirm). Same "
         "command form: `git add --pathspec-from-file=reports/paper-v1-2026-11-27/C11/commit-list-simulation.txt` (no "
         "`-f` needed: simulation/ is not ignored).", "",
         "| status | file |", "|---|---|"]
    L += [f"| {'new' if s == '??' else 'changed' if s == 'M' else s} | `{p}` |" for s, p in sim]
    L.append("")
    return L


def main():
    c1, c2 = [], []
    L = ["# C11 additions 1, 2, 4: scenarios, video usability, commit list (user note 2026-11-27)", "",
         "Existing runs and code only; run folders read only; nothing committed. Grouping v2 and detector v3 unchanged. "
         "FlowBot (addition 3, Part 2) follows separately. Marks: M measured, G guess. Compute for 2: 6 cores, < 4 GB, "
         "70 s wall.", ""]
    L += scenarios(c1)
    L += usability(c2)
    L += commit_lists()
    MD.write_text("\n".join(L) + "\n")
    wcsv("c11b-scenarios.csv", [{k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in r.items()} for r in c1])
    wcsv("c11b-usability.csv", c2)
    print(MD, len(L))


if __name__ == "__main__":
    main()

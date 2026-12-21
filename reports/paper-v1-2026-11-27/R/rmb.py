#!/usr/bin/env python3
"""TASK 'micro-benchmark table for detection': one change at a time next to its default cell. Frozen detector n = 6 (and
GCC), video flows without sub-ctrl, each cell's repetitions summed (way A inside the configuration). Reads DIR/f6/rows.jsonl.

    rmb.py --out DIR      -> DIR/mb.md, DIR/mb.csv

Defaults (FLAG): v3 cells -> v3-C2-sburst-s030u070-<queue>; v4 cells (main, K6, B4) -> v4-A2-sburst-def-<queue>; same queue
type. Factors = S1 columns, grouped where they move together by design (FLAG):
  stimulus      type, stim_kinds, stim_u, stim_d_s, stim_windows
  jitter        jitter, reverse_path
  bitrates / s  bitrates_kbps and s together (the share s follows the bitrates); s alone is its own factor
  queue limit   queue_limits counts as a factor only when it is the only difference (queue depth cells); otherwise the packet
                limits follow the bottleneck capacity / RTT and are reported as 'limits follow'
  sender_queue_ms compared as numbers ('1000 (default)' = 1000)
  every other S1 column (cc, fps, gop_ms, ip_ratio, keyframe_phases_ms, topology, access_delay_ms, random_loss, churn,
  client_buffer_ms, adaptation, background kind, U) is one factor.
"""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rpool as RP  # noqa: E402
import rq3  # noqa: E402

R = RP.R
P1 = RP.P1
NOC = R.NOC[1]
GROUP = {"type": "stimulus", "stim_kinds": "stimulus", "stim_u": "stimulus", "stim_d_s": "stimulus", "stim_windows": "stimulus",
         "jitter": "jitter", "reverse_path": "jitter", "bitrates_kbps": "bitrates", "s": "s"}
COLS = ["ep", "starts", "P_C", "P_O", "R", "AON", "FA_C", "D50", "D90", "H_L"]


def factors(c):
    d = {k: c[k] for k in rq3.KEYS}
    b = rq3.bg(c)
    d["bg"], d["s"], d["U"] = b[0], b[1], b[2]
    m = re.match(r"([0-9.]+)", d["sender_queue_ms"] or "")
    d["sender_queue_ms"] = m.group(1) if m else d["sender_queue_ms"]
    d["queue_limits"] = c["queue_limits"]
    return d


def diff(a, b):
    D = [k for k in a if a[k] != b[k]]
    g = set(GROUP.get(k, k) for k in D if k != "queue_limits")
    if "bitrates" in g and "s" in g:
        g = (g - {"bitrates", "s"}) | {"bitrates / s"}
    lim = "queue_limits" in D
    if lim and not g:
        g = {"queue depth"}
        lim = False
    return sorted(g), lim, D


def met(rs, det):
    m = RP.metrics(rs, det, NOC)
    if m is None:
        return None
    return m


def main(out):
    import b3
    C = rq3.cellinfo()
    rows = [r for r in R.jl(out / "f6" / "rows.jsonl") if "error" not in r]
    stepb = set()
    for x in open(b3.STEPB):
        if x.strip() and '"error"' not in x[:300]:
            h = json.loads(x[:x.index(', "duration"')] + "}")
            stepb.add((h["campaign"], h["run"]))
    rm = {r["run"] for r in csv.DictReader(open(P1 / "S2" / "A1-removed-runs.csv"))}
    b4 = set()
    for it in json.load(open(P1.parent / "paper-v1-2026-11-26" / "B4" / "runs.json")):
        b4.add((it["path"].rstrip("/").split("/")[-2], it["path"].rstrip("/").split("/")[-1]))
    byc, lst = defaultdict(list), defaultdict(set)
    for r in rows:
        k = (r["campaign"], r["run"])
        if r["run"] in rm or r.get("aqm") == "cake":
            continue
        name = "main" if k in stepb else "K6" if r["campaign"] == R.K6 else "B4" if k in b4 else None
        if name:
            byc[R.cell(r["run"])].append(r)
            lst[R.cell(r["run"])].add(name)
    gen = lambda c: "v3" if c.startswith("v3-") else "v4"  # noqa: E731
    DEF = {(gen(c), C[c]["queues"]): c for c in byc if c.startswith(("v3-C2-sburst-s030u070-", "v4-A2-sburst-def-"))}
    one, multi, nodef = [], [], []
    for c in sorted(byc):
        if c in DEF.values():
            continue
        d = DEF.get((gen(c), C[c]["queues"]))
        if not d:
            nodef.append(c)
            continue
        g, lim, D = diff(factors(C[c]), factors(C[d]))
        if len(g) == 1:
            one.append((g[0], c, d, lim))
        elif g:
            multi.append((c, d, g))
    one.sort(key=lambda t: (t[0], t[1]))

    def cellstr(m, k):
        if m is None:
            return "-"
        if k in ("ep", "starts"):
            return str(m[k])
        return RP.fmt(k, m[k])
    L = ["# Micro-benchmark table: one change at a time (frozen detector n = 6; video flows, without sub-ctrl; repetitions summed per cell)", "",
         f"Rows: {out}/f6/rows.jsonl. Lists: main, K6, B4 (CAKE and the S2/A1 removed runs out). Factor rule: R/rmb.py docstring.", "",
         "## Default cells", "", "| generation | queue | default cell | runs | lists |", "|---|---|---|---|---|"]
    for (g, q), c in sorted(DEF.items()):
        L.append(f"| {g} | {q} | {c} | {len(byc[c])} | {', '.join(sorted(lst[c]))} |")
    hdr = ("| change | cell | list | runs | GT-L episodes | alarm starts | P rule C | P rule O | onset R | alarm-on R | FA rule C | delay p50 / p90 ms | on at harm "
           "| default | def runs | def P rule C | def P rule O | def onset R | def alarm-on R | def FA rule C | def delay p50 / p90 | def on at harm |")
    L += ["", "## One-change cells, our detector", "", "'limits follow' = the pfifo / RED packet limits differ too, because they are sized to "
          "the bottleneck capacity or RTT. A row without GT-L episodes shows the FA rate and the alarm starts only. FEW = fewer than 3 runs.", "",
          hdr, "|" + "---|" * 22]
    csvrows = []
    for g, c, d, lim in one:
        m, md = met(byc[c], "f6:n6"), met(byc[d], "f6:n6")
        runs = len(byc[c])
        few = " **FEW**" if runs < 3 else ""
        noep = m is not None and m["ep"] == 0
        cols = ["P_C", "P_O", "R", "AON"]
        if noep:
            left = " | ".join(["-"] * 4) + f" | {cellstr(m, 'FA_C')} | - | -"
        else:
            left = " | ".join(cellstr(m, k) for k in cols) + f" | {cellstr(m, 'FA_C')} | {cellstr(m, 'D50')} / {cellstr(m, 'D90')} | {cellstr(m, 'H_L')}"
        right = " | ".join(cellstr(md, k) for k in cols) + f" | {cellstr(md, 'FA_C')} | {cellstr(md, 'D50')} / {cellstr(md, 'D90')} | {cellstr(md, 'H_L')}"
        L.append(f"| {g}{' (limits follow)' if lim else ''} | {c}{few} | {', '.join(sorted(lst[c]))} | {runs} | {m['ep'] if m else '-'} | {m['starts'] if m else '-'} | "
                 f"{left} | {d} | {len(byc[d])} | {right} |")
        mg, mgd = met(byc[c], "D2-gcc"), met(byc[d], "D2-gcc")
        csvrows.append({"change": g, "limits_follow": lim, "cell": c, "lists": "+".join(sorted(lst[c])), "runs": runs, "default": d, "default_runs": len(byc[d]),
                        **{f"ours_{k}": (m or {}).get(k) for k in COLS}, **{f"def_ours_{k}": (md or {}).get(k) for k in COLS},
                        **{f"gcc_{k}": (mg or {}).get(k) for k in ("D50", "D90", "FA_C")}, **{f"def_gcc_{k}": (mgd or {}).get(k) for k in ("D50", "D90", "FA_C")}})
    L += ["", "## One-change cells, GCC overuse detector", "", "| change | cell | runs | delay p50 / p90 ms | FA rule C | default | def delay p50 / p90 ms | def FA rule C |",
          "|---|---|---|---|---|---|---|---|"]
    for g, c, d, lim in one:
        m, md = met(byc[c], "D2-gcc"), met(byc[d], "D2-gcc")
        L.append(f"| {g} | {c}{' **FEW**' if len(byc[c]) < 3 else ''} | {len(byc[c])} | {cellstr(m, 'D50')} / {cellstr(m, 'D90')} | {cellstr(m, 'FA_C')} | {d} | "
                 f"{cellstr(md, 'D50')} / {cellstr(md, 'D90')} | {cellstr(md, 'FA_C')} |")
    L += ["", "## Cells that differ from their default in more than one factor (not in the table)", ""]
    for c, d, g in multi:
        L.append(f"- {c} ({', '.join(sorted(lst[c]))}) vs {d}: {', '.join(g)}")
    L += ["", f"Cells with no default of their queue type: {', '.join(nodef) or 'none'}", ""]
    # 6. aggregated, way A (mean over configurations), main list
    mainr = [r for c, g in byc.items() if "main" in lst[c] for r in g if (r["campaign"], r["run"]) in stepb]
    grp = [(f"queue {q}", [r for r in mainr if r["aqm"] == q]) for q in ("pfifo", "codel", "pie", "fq_codel", "red", "mixab")]
    grp += [("BBR", [r for r in mainr if "copa" not in r["run"]]), ("Copa, all", [r for r in mainr if "copa" in r["run"]]),
            ("Copa without v4-C1-sjoin-copa-pfifo", [r for r in mainr if "copa" in r["run"] and R.cell(r["run"]) != "v4-C1-sjoin-copa-pfifo"])]
    ks = ["P_C", "P_O", "R", "AON", "D50", "D90", "FA_C", "FA_O", "H_L"]
    L += ["## Aggregated by queue type and congestion controller (main list, way A: mean over configurations)", "",
          "| group | cfg | runs | " + " | ".join(dict((x[0], x[1]) for x in RP.COLS)[k] for k in ks) + " |", "|---|---|---|" + "---|" * len(ks)]
    for name, rs in grp:
        _P, A, _B, _d = RP.compute(rs, "f6:n6", NOC)
        cells = []
        for k in ks:
            v = [a[k] for a in A.values() if a[k] is not None]
            cells.append(RP.fmt(k, float(np.mean(v))) + (f" ({len(v)})" if len(v) != len(A) else "") if v else "-")
        L.append(f"| {name}{R.few(len(rs))} | {len(A)} | {len({(r['campaign'], r['run']) for r in rs})} | " + " | ".join(cells) + " |")
    L.append("")
    (out / "mb.md").write_text("\n".join(L) + "\n")
    with open(out / "mb.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(csvrows[0]))
        w.writeheader()
        w.writerows(csvrows)
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    out = Path(a[a.index("--out") + 1]).resolve()
    assert not str(out).startswith(("/tmp", str(P1.parents[1].resolve()))), "output must be outside /tmp and quiclab"
    main(out)

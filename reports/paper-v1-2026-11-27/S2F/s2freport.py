#!/usr/bin/env python3
"""S2-F report: frozen (onset) against variant (alarm time), 184 emulation grouping runs pooled and per list.
Frozen: D4 n = 6 caches + S2-C rows (plan rule, ARI hook). Variant: S2F caches + rows-arr. Per-client times: frozen
events rebuilt from the real G = 72 triples captured in the variant build (S2E/arrspread.one, checked equal to the
cached events), variant events from the -raw.pkl member times. Carried onsets counted on the same triples.
"""
import csv
import json
import pickle
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "S2B"), str(P1 / "S2C"), str(P1 / "S2E")]
import s2b  # noqa: E402
import s2breport as R  # noqa: E402
import s2creport as C  # noqa: E402
import s2e as E  # noqa: E402
import arrspread as A  # noqa: E402

SCR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/s2f")
S2C_ROWS = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/s2c/rows-emu.jsonl")
SETS = [("emulation pooled 184", lambda s: s in ("emulation", "emulation, held-out")),
        ("list 77 (v4-K1 44, v3 33)", lambda s: s == "emulation"),
        ("list 107 (v4-K2 69, v4-K3 28, v4-K1 10)", lambda s: s == "emulation, held-out")]


def q(v):
    return f"{np.percentile(v, 50):.3f} / {np.percentile(v, 90):.3f}" if len(v) else "-"


TEST = "--test" in sys.argv


def main():
    paths = s2b.emu_paths()
    frozen = {json.loads(x)["run"]: json.loads(x) for x in open(s2b.BUILD6)}
    var = {json.loads(x)["run"]: json.loads(x) for x in open(SCR / ("build-arr-test.jsonl" if TEST else "build-arr.jsonl")) if '"error"' not in x[:300]}
    rows_f = {r["run"]: r for r in map(json.loads, S2C_ROWS.read_text().splitlines()) if "error" not in r}
    rows_v = {r["run"]: r for r in map(json.loads, (SCR / ("rows-arr-test.jsonl" if TEST else "rows-arr.jsonl")).read_text().splitlines()) if "error" not in r}
    runs = sorted(var)
    st = {}
    check = {"equal": 0, "differ": []}
    carried = [0, 0, 0]
    for run in runs:
        p, sset = paths[run]
        bare = run.split("-", 2)[2] if run.startswith("HO-") else run      # spans are saved under the run folder's name
        sp = json.loads((SCR / "spans" / f"{bare}.json").read_text())
        fev = pickle.loads(Path(frozen[run]["cache"]).read_bytes())["events"]
        ok, _n, _nc, fsp = A.one(run, p, sp, fev)
        if ok:
            check["equal"] += 1
        else:
            check["differ"].append(run)
        raw = pickle.loads((SCR / "cache-arr" / f"{run}-a-raw.pkl").read_bytes())
        vsp = [max(m.values()) - min(m.values()) for _t0, _c, m in raw if len(m) >= 2]
        st[run] = {"set": sset, "f_n": [c for *_, c in fev], "v_n": [len(m) for *_, m in raw],
                   "f_onset_spread": [b for _a, b in fsp], "f_alarm_spread": [a for a, _b in fsp], "v_alarm_spread": vsp}
        for f, v in sp.items():
            if f == "sub-ctrl":
                continue
            prev = None
            for a, b, o in v:
                if a >= 5.0:
                    carried[0] += 1
                    if prev is not None and abs(o - prev[2]) < 1e-9:
                        carried[1] += 1
                    if prev is not None and o < prev[1] - 1e-9:
                        carried[2] += 1
                prev = (a, b, o)
    L = [f"Runs: variant {len(runs)}; frozen events rebuilt from the captured triples equal to the cached ones in "
         f"{check['equal']} runs (differ: {check['differ'][:5]}).", "",
         "| set | column | runs | events | events with >= 2 clients | clients per event p50 / p90 | spread in an event p50 / p90 s (onset; alarm) | "
         "end F1 | ARI (a) | exact / true leaves | split leaves | mixed groups | clients outside (share) | exact share after 1 / 3 / 10 own events |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    out = []
    for name, pred in SETS:
        rr = [r for r in runs if pred(st[r]["set"])]
        if not rr:
            continue
        for col, key, rows in (("frozen (onset)", "f", rows_f), ("variant (alarm time)", "v", rows_v)):
            n = [x for r in rr for x in st[r][f"{key}_n"]]
            n2 = [x for x in n if x >= 2]
            if key == "f":
                spread = f"{q([x for r in rr for x in st[r]['f_onset_spread']])}; {q([x for r in rr for x in st[r]['f_alarm_spread']])}"
            else:
                spread = f"-; {q([x for r in rr for x in st[r]['v_alarm_spread']])}"
            rs = [rows[r] for r in rr if r in rows]
            x = R.metrics(rs, "v2")
            a = C.ari_of(rs, "v2")
            ks = [E.cells(rs, "v2", k) for k in (1, 3, 10)]
            ex = " / ".join("-" if c is None else f"{c['exact_share']:.3f}" for c in ks)
            L.append(f"| {name} | {col} | {len(rs)} | {len(n)} | {len(n2)} | {np.percentile(n, 50):.0f} / {np.percentile(n, 90):.0f} | {spread} | "
                     f"{x['F1']:.3f} | {a['a']:.3f} | {x['exact']} / {x['leaves']} | {x['split']} | {x['mixed']} | "
                     f"{x['outside']} ({x['outside'] / max(1, x['clients']):.3f}) | {ex} |")
            out.append([name, col, len(rs), len(n), len(n2), x["F1"], a["a"], x["exact"], x["leaves"], x["split"], x["mixed"],
                        x["outside"], x["clients"]] + [None if c is None else c["exact_share"] for c in ks])
    fa = [x for r in runs for x in st[r]["f_alarm_spread"]]
    fo = [x for r in runs for x in st[r]["f_onset_spread"]]
    L += ["", f"Frozen events with >= 2 clients, all {len(runs)} runs: onset spread {q(fo)} s, alarm-time spread {q(fa)} s "
          f"({len(fo)} events).",
          f"Carried onsets (an alarm whose onset equals the previous alarm's onset of the same client), {len(runs)} runs: "
          f"{carried[1]} of {carried[0]} alarm starts ({carried[1] / max(1, carried[0]):.4f}); onset before the previous "
          f"alarm's end: {carried[2]} ({carried[2] / max(1, carried[0]):.4f})."]
    if TEST:
        print("\n".join(L))
        return
    (HERE / "s2f.md").write_text("\n".join(L) + "\n")
    with open(HERE / "s2f.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["set", "column", "runs", "events", "events >= 2", "end F1", "ARI a", "exact", "true leaves", "split", "mixed",
                    "outside", "clients", "exact share k1", "k3", "k10"])
        w.writerows(out)
    print("\n".join(L))


if __name__ == "__main__":
    main()

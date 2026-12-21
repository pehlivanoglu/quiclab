#!/usr/bin/env python3
"""C14 part B tables from scratchpad c14/rows-b.jsonl -> C14/c14b-table.md (+ .csv: every run, truth, variant),
C14/c14b-u1cuts.md (per run: U1 cuts between / within true leaves)"""
import csv
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "S2C"), str(HERE.parent / "S2B")]
import s2creport as C  # noqa: E402
import s2breport as R  # noqa: E402

SCR = Path("/tmp/claude-1001/-home-ubuntu-Research-Repos-multirelay/b3b4d4fa-c4df-4d42-a092-054bbcc96886/scratchpad/c14")
FAM = ("hconc", "sbnsb", "fbload", "fbcross", "fblag", "fbscale", "fbcold")
HEAD = ("| set | truth | variant | runs | end F1 | ARI (a) | exact / true leaves | split | mixed | outside | wrong merges end / "
        "during | U1 cuts (between / within leaves) | U2 clients NA | correct v2 splits delayed / prevented | ms per event |")


def agg(rs, truth, key):
    ps = [{"events": r["events"], "leaves": r["truth"][truth]["leaves"], "methods": {"m": r["truth"][truth]["rows"][key]}} for r in rs]
    m = R.metrics(ps, "m")
    a = C.ari_of(ps, "m")
    xs = [r["truth"][truth]["rows"][key] for r in rs]
    s = lambda f: sum((x.get(f) or 0) for x in xs)  # noqa: E731
    return {"runs": len(rs), "F1": m["F1"], "ARI": a["a"] if a else None, "exact": m["exact"], "leaves": m["leaves"], "split": m["split"],
            "mixed": m["mixed"], "outside": m["outside"], "we": s("wrong_end"), "wd": s("wrong_events"),
            "u1": sum(x["stats"]["u1_cuts"] for x in xs), "u1b": s("u1_between"), "u1w": s("u1_within"),
            "u2": sum(x["stats"]["u2_moved_clients"] for x in xs), "dl": s("delayed"), "pv": s("prevented"),
            "bc": sum(x.get("base_correct", x.get("correct_splits", 0)) for x in xs),
            "ms": float(np.mean([(x["reader_ms"] or 0) + (x["merge_ms"] or 0) for x in xs]))}


def fmt(name, truth, key, x, v2=False):
    dp = "-" if v2 else f"{x['dl']} / {x['pv']} of {x['bc']}"
    return (f"| {name}{R.few(x['runs'])} | {truth} | {key.replace("|", " ")} | {x["runs"]} | {R.f3(x['F1'])} | {R.f3(x['ARI'])} | {x['exact']} / {x['leaves']} | "
            f"{x['split']} | {x['mixed']} | {x['outside']} | {x['we']} / {x['wd']} | {x['u1']} ({x['u1b']} / {x['u1w']}) | {x['u2']} | "
            f"{dp} | {x['ms']:.3f} |")


def main():
    rows = [json.loads(x) for x in (SCR / "rows-b.jsonl").read_text().splitlines() if x.strip()]
    bad = [r for r in rows if "error" in r]
    rows = [r for r in rows if "error" not in r]
    not30 = [r["run"] for r in rows if abs(r["T"] - 0.033) > 1e-3]
    rows = sorted([r for r in rows if abs(r["T"] - 0.033) <= 1e-3], key=lambda r: (FAM.index(r["family"]), r["run"]))
    keys = list(rows[0]["truth"]["leaf"]["rows"]) if rows else []
    groups = [(f, [r for r in rows if r["family"] == f]) for f in FAM]
    groups += [("paper 6 (hconc + sbnsb)", [r for r in rows if r["family"] in ("hconc", "sbnsb")]),
               ("fb* 54 (out of the paper)", [r for r in rows if r["family"].startswith("fb")]), ("all runs", rows)]
    L = ["**Few runs: every family below has 3-22 runs; a go / no-go trial, not a result.**", "",
         f"Runs read {len(rows)} at 33 ms ticks (30 fps); not 30 fps: {not30}; errors {len(bad)} {[b['run'] for b in bad]}.", ""]
    Cv = []
    for truth in ("leaf", "merged"):
        L += [f"### Truth: {truth} {'(the plan leaves)' if truth == 'leaf' else '(C11 second truth: leaves congested together merged)'}", "",
              HEAD, "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for name, rs in groups:
            if not rs:
                continue
            for k in keys:
                x = agg(rs, truth, k)
                L.append(fmt(name, truth, k, x, k == "v2"))
            L.append("| | | | | | | | | | | | | | | |")
        L.append("")
    for r in rows:
        for truth in ("leaf", "merged"):
            for k in keys:
                x = agg([r], truth, k)
                Cv.append([r["run"], r["family"], truth, k] + [x[f] for f in ("F1", "ARI", "exact", "leaves", "split", "mixed", "outside",
                                                                              "we", "wd", "u1", "u1b", "u1w", "u2", "dl", "pv", "bc", "ms")])
    (HERE / "c14b-table.md").write_text("\n".join(L) + "\n")
    with open(HERE / "c14b-table.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["run", "family", "truth", "variant", "end F1", "ARI a", "exact", "true leaves", "split", "mixed", "outside",
                    "wrong end", "wrong during", "u1 cuts", "u1 between leaves", "u1 within a leaf", "u2 NA clients", "delayed",
                    "prevented", "base correct splits", "ms per event"])
        w.writerows(Cv)
    U = ["U1 cuts per run: between = no true leaf on both sides of the cut; within = a true leaf cut apart. Leaf truth / merged truth.", "",
         "| run | family | variant | cuts | leaf truth: between / within | merged truth: between / within |", "|---|---|---|---|---|---|"]
    for r in rows:
        for k in keys:
            if not (k.startswith("U1") or k.startswith("both")):
                continue
            a, b = r["truth"]["leaf"]["rows"][k], r["truth"]["merged"]["rows"][k]
            if a["stats"]["u1_cuts"]:
                U.append(f"| {r['run']} | {r['family']} | {k} | {a['stats']['u1_cuts']} | {a['u1_between']} / {a['u1_within']} | "
                         f"{b['u1_between']} / {b['u1_within']} |")
    (HERE / "c14b-u1cuts.md").write_text("\n".join(U) + "\n")
    print("\n".join(L[:6]))


if __name__ == "__main__":
    main()

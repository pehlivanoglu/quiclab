#!/usr/bin/env python3
"""Coverage of the evaluation run lists (task 2026-12-01, Part 1). Reading only.

Lists: detection main list (F6/f6curve.main_items, 539 runs) and grouping list (the 184 emulation grouping runs,
analysis-cache s2b/build-n6.jsonl sets 'emulation' and 'emulation, held-out'). Configuration = run name without -rN
(held-out prefix HO-Kn- kept, as in every report); its factors from S1/s1-cells.csv (cell = configuration without the
HO-Kn- prefix). Queue: S1 'queues' (several queues listed = mixed). Load U and video share s: S1 'background'.

    cov.py   -> R/cov.md, R/cov.csv (one row per configuration and list)
"""
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(HERE), str(P1 / "F6"), str(P1 / "D4")]
CR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
QN = {"pfifo": "drop-tail", "codel": "CoDel", "pie": "PIE", "red": "RED", "fq_codel": "FQ-CoDel"}
QORDER = ("drop-tail", "CoDel", "PIE", "RED", "FQ-CoDel", "mixed / other")


def cfg(run):
    return re.sub(r"-r\d+$", "", run)


def cell(c):
    return re.sub(r"^HO-K\d-", "", c)


def lists():
    import f6curve
    det = [(rd.parent.name, rd.name) for rd in f6curve.main_items()]
    grp = []
    for x in open(CR / "s2b" / "build-n6.jsonl"):
        m = json.loads(x)
        if m.get("cfg") == "a" and "error" not in m and m["set"] in ("emulation", "emulation, held-out"):
            grp.append((None, m["run"]))
    return {"detection": det, "grouping": grp}


def factors(S, c):
    x = S.get(cell(c))
    if x is None:
        return None
    m = re.match(r"(\w*) \(s ([\d.]*), U ([\d.]*), point (\w*)\)", x["background"])
    q = x["queues"]
    return {"type": x["type"], "family": x["family"], "block": x["block"], "campaign": x["campaign"],
            "queue": QN.get(q, "mixed / other"), "queue_raw": q, "cc": {"bbr": "BBR", "copa": "Copa"}.get(x["cc"], x["cc"] or "-"),
            "U": m.group(3) if m else "-", "s": m.group(2) if m else "-", "point": m.group(4) if m else "-",
            "bg": m.group(1) if m else "-", "topology": x["topology"], "fps": x["fps"], "gop": x["gop_ms"], "ip": x["ip_ratio"],
            "bitrates": x["bitrates_kbps"], "sender_queue": x["sender_queue_ms"], "adaptation": x["adaptation"],
            "base_rtt": x["base_rtt_ms"], "stim": x["stim_kinds"], "jitter": x["jitter"], "random_loss": x["random_loss"],
            "run_length": x["run_length_s"], "seeds": x["seeds"]}


def main():
    S = {x["cell"]: x for x in csv.DictReader(open(P1 / "S1" / "s1-cells.csv"))}
    L = ["# Coverage of the evaluation run lists (measured from the lists and S1/s1-cells.csv)", "",
         "Detection: main list (F6/f6curve.main_items). Grouping: the 184 emulation grouping runs. Configuration = run "
         "name without -rN. Each cell: configurations / runs. Queue 'mixed / other' = a configuration whose S1 'queues' "
         "lists more than one queue type. Code: R/cov.py; one row per configuration: R/cov.csv.", ""]
    rows = []
    for name, runs in lists().items():
        by = defaultdict(list)
        for camp, run in runs:
            by[cfg(run)].append(run)
        F = {c: factors(S, c) for c in by}
        miss = [c for c, f in F.items() if f is None]
        F = {c: f for c, f in F.items() if f}
        for c, f in F.items():
            rows.append({"list": name, "configuration": c, "runs": len(by[c]), **f})
        key = "type" if name == "detection" else "family"
        L += [f"## {name}: {len(by)} configurations, {len(runs)} runs" + (f" (not in S1: {', '.join(miss)})" if miss else ""), ""]
        for part, dims in (("a/b", ("queue",)), ("c", ("U", "s"))):
            for dim in dims:
                vals = QORDER if dim == "queue" else sorted({f[dim] for f in F.values()})
                for cc in sorted({f["cc"] for f in F.values()}):
                    sub = {c: f for c, f in F.items() if f["cc"] == cc}
                    L += [f"### {part}. {name}, {key} x {'queue type' if dim == 'queue' else {'U': 'load U', 's': 'video share s'}[dim]}, {cc} "
                          f"({len(sub)} configurations, {sum(len(by[c]) for c in sub)} runs)", "",
                          f"| {key} | " + " | ".join(vals) + " | total |", "|---|" + "---|" * (len(vals) + 1)]
                    for t in sorted({f[key] for f in sub.values()}):
                        cells = []
                        for v in vals:
                            cs = [c for c, f in sub.items() if f[key] == t and f[dim] == v]
                            cells.append(f"{len(cs)} / {sum(len(by[c]) for c in cs)}" if cs else "")
                        cs = [c for c, f in sub.items() if f[key] == t]
                        L.append(f"| {t} | " + " | ".join(cells) + f" | {len(cs)} / {sum(len(by[c]) for c in cs)} |")
                    tot = [f"{len([c for c in sub if sub[c][dim] == v])} / {sum(len(by[c]) for c in sub if sub[c][dim] == v)}" for v in vals]
                    L += ["| total | " + " | ".join(tot) + f" | {len(sub)} / {sum(len(by[c]) for c in sub)} |", ""]
        one = sorted(c for c in by if len(by[c]) == 1)
        L += [f"### d. {name}: configurations with one repetition ({len(one)})", "", ", ".join(one) if one else "none", ""]
        L += [f"### e. {name}: dimensions where one value holds more than three quarters of the configurations", "",
              "| dimension | value | share of configurations | other values (configurations) |", "|---|---|---|---|"]
        for dim in ("queue", "cc", "U", "s", "point", "bg", "topology", "fps", "gop", "ip", "bitrates", "sender_queue",
                    "adaptation", "base_rtt", "jitter", "random_loss", "campaign"):
            cnt = Counter(f[dim] for f in F.values())
            v, n = cnt.most_common(1)[0]
            if n / len(F) > 0.75:
                L.append(f"| {dim} | {v or '(empty)'} | {n / len(F):.2f} ({n} of {len(F)}) | " +
                         ", ".join(f"{k or '(empty)'}: {m}" for k, m in cnt.most_common()[1:]) + " |")
        L.append("")
    with open(HERE / "cov.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    (HERE / "cov.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()

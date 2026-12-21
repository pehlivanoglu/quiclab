#!/usr/bin/env python3
"""Per-client miss / false-alarm / NA rates measured on the testbed (NPR-C test d, user 2026-11-22).

    het_rates.py   -> het-rates.json (the per-client pool), het-rates.md

Source: the 263 development runs (reports/npr-step0b-2026-11-17/rows.jsonl), their E1-0.5 events, truth leaves.
Per client c (with leaf L); "hot for c" = some hot truth set of the event (leaf or upper level, e.g. "up") holds c:
  miss rate  = events hot for c, c observed (not NA) and c not in the 1s / events with L hot and c observed
  false-alarm rate = events not hot for c, c observed and c in the 1s / events with L not hot and c observed
  NA rate    = events in which c is NA / all events of the run
Pool (FLAG): clients with >= 10 observed hot events and >= 10 observed cold events (fewer events make the rate mostly
counting noise; the threshold is reported with the spread it leaves). Client bitrate = topology.yaml rate_kbps.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "reports"))
from runpath import run_dir  # noqa: E402

MIN_EV = 10


def main():
    pool, allc = [], []
    for x in (ROOT / "reports" / "npr-step0b-2026-11-17" / "rows.jsonl").read_text().splitlines():
        if not x.strip():
            continue
        r = json.loads(x)
        if "error" in r or not r["truth"]:
            continue
        leaf = {c: n for n, v in r["truth"].items() if v["level"] == "leaf" for c in v["members"]}
        try:
            topo = yaml.safe_load((run_dir(r["campaign"], r["run"]) / "topology.yaml").read_text())
            rate = {s: v.get("rate_kbps") for s, v in topo["subscribers"].items()}
        except Exception:  # noqa: BLE001
            rate = {}
        ev = r["cands"]["E1-0.5"]
        for c in r["clients"]:
            if c not in leaf:
                continue
            h = hm = co = cf = na = 0
            for e in ev:
                if c in e["na"]:
                    na += 1
                    continue
                if any(c in r["truth"][n]["members"] for n in e.get("hot", []) if n in r["truth"]):
                    h += 1
                    hm += c not in e["ones"]
                else:
                    co += 1
                    cf += c in e["ones"]
            d = {"run": r["run"], "client": c, "rate_kbps": rate.get(c), "hot": h, "cold": co,
                 "m": hm / h if h else None, "f": cf / co if co else None, "na": na / len(ev) if ev else None}
            allc.append(d)
            if h >= MIN_EV and co >= MIN_EV:
                pool.append(d)
    (HERE / "het-rates.json").write_text(json.dumps(pool))
    L = ["# Per-client miss / false-alarm / NA rates on the testbed (2026-11-22)\n", __doc__.split("\n\n", 2)[2].strip() + "\n",
         f"Clients measured: {len(allc)}; in the pool (>= {MIN_EV} hot and >= {MIN_EV} cold observed events): {len(pool)}.\n",
         "| bitrate kb/s | clients in pool | miss p10 / p50 / p90 / max | false alarm p10 / p50 / p90 / max | NA p50 / p90 |",
         "|---|---|---|---|---|"]
    by = defaultdict(list)
    for d in pool:
        by[d["rate_kbps"]].append(d)
    q = lambda v: " / ".join(f"{np.percentile(v, p):.3f}" for p in (10, 50, 90)) + f" / {max(v):.3f}"  # noqa: E731
    for k in sorted(by, key=lambda z: (z is None, z)):
        v = by[k]
        L.append(f"| {k} | {len(v)} | {q([d['m'] for d in v])} | {q([d['f'] for d in v])} | "
                 f"{np.median([d['na'] for d in v]):.3f} / {np.percentile([d['na'] for d in v], 90):.3f} |")
    L.append(f"| all | {len(pool)} | {q([d['m'] for d in pool])} | {q([d['f'] for d in pool])} | "
             f"{np.median([d['na'] for d in pool]):.3f} / {np.percentile([d['na'] for d in pool], 90):.3f} |")
    L.append("")
    (HERE / "het-rates.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()

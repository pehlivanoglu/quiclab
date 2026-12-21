#!/usr/bin/env python3
"""Stage C summary over sim-dm/<run>/rows.jsonl (dm_sim.py): last read and K = 5 per reader and matrix."""
import json
from pathlib import Path
HERE = Path(__file__).resolve().parent
NAMES = ("NPR-A", "NPR-B", "NPR-C conf", "NPR-C fixed conf", "NPR-C prov", "NPR-C fixed prov")
KEY = {"NPR-A": "A", "NPR-B": "B", "NPR-C conf": "C", "NPR-C prov": "C", "NPR-C fixed conf": "F", "NPR-C fixed prov": "F"}
L = ["# Stage C runs: readers on the alarm matrix and D1 / D2 / D3 (PROVISIONAL settings; 2026-11-22)\n",
     "Per run: cell = pair precision / pair recall / leaf F1 / groups:true at K = 5 and at the last read; first correct "
     "leaf (event, s from the first stimulus); CPU ms per event of the reader. Source: sim-dm/<run>/<run>.md.\n"]
for f in sorted(HERE.glob("sim-dm/*/rows.jsonl")):
    r = json.loads(f.read_text().splitlines()[-1])
    sets = list(r["settings"])
    L.append(f"## {r['run']} — {r['clients']} clients, leaves {r['leaves']}, {r['events']} events; matrix builder "
             f"{r['build_per_event_ms_p50']:.1f} ms per event (D1-D3)\n")
    L.append("| reader | " + " | ".join(sets) + " |")
    L.append("|---" * (1 + len(sets)) + "|")
    for nm in NAMES:
        cells = []
        for s in sets:
            d = r["settings"][s]
            sc = d["scores"]
            ks = sorted(int(k) for k in sc)
            def c(k):
                x = sc.get(str(k), sc.get(k, {})).get(nm)
                return "-" if not x else f"{x['prec'] or 0:.2f}/{x['rec'] or 0:.2f}/{x['lf1']:.2f}/{x['groups']}:{x['true']}"
            k5 = max([k for k in ks if k <= 5] or [ks[0]])
            fl = d["first"].get(nm)
            cpu = d.get("cpu_ms_per_event", {}).get(KEY[nm])
            cells.append(f"K5 {c(k5)}; last {c(ks[-1])}; first {('%d ev %.0f s' % tuple(fl)) if fl else 'none'}; "
                         f"{cpu:.1f} ms" if cpu is not None else "-")
        L.append(f"| {nm} | " + " | ".join(cells) + " |")
    L.append("")
(HERE / "sim-summary.md").write_text("\n".join(L) + "\n")
print("\n".join(L))

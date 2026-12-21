"""Scenarios table facts (read-only): plans of all campaign run folders, the 546-run detector list (detpass rows),
the dev / held-out grouping lists. Prints JSON rows grouped by scenario type."""
import csv, json, re, sys
from collections import Counter, defaultdict
from pathlib import Path
Q = Path("/home/ubuntu/Research/Repos/multirelay/quiclab")
EXT = Path("/mnt/sbddisk/quiclab")
camps = sorted([p for p in (Q / ".runs").glob("2026-*") if p.is_dir()] + [p for p in (EXT / ".runs").glob("2026-*") if p.is_dir()])
det546 = {json.loads(l)["run"] for l in open(Q / "reports/detpass-2026-11-21/rows/rows.jsonl")}
SP = Path(sys.argv[1])
dev = {Path(l.strip()).name for l in open(SP / "dev-runs.txt") if l.strip()}
ho = {Path(l.strip()).name for l in open(SP / "heldout-runs.txt") if l.strip()}
def yget(txt, key):
    m = re.search(rf"^\s*{key}:\s*(\S+)", txt, re.M); return m.group(1) if m else None
rows = []
for c in camps:
    for rd in sorted(c.iterdir()):
        pf = rd / "v3-plan.json"
        if not pf.exists(): continue
        p = json.load(open(pf))
        if str(p.get("block", "")).upper().startswith("G") and p.get("type") == "gate": continue
        eg = p.get("egress", {})
        shaped = [n for n, v in eg.items() if v.get("shaped", True)]
        clients = sorted(set().union(*[set(v["clients"]) for v in eg.values()])) if eg else []
        topo = (rd / "topology.yaml").read_text() if (rd / "topology.yaml").exists() else ""
        ccs = set(re.findall(r"cc_algo:\s*(\S+)", topo)) or {"bbr"}
        st = []
        if (rd / "v3-stimuli.csv").exists():
            st = list(csv.DictReader(open(rd / "v3-stimuli.csv")))
        kinds = Counter(r["kind"] for r in st)
        tg = Counter(r["target"] for r in st)
        us = sorted({r["u_nominal"] for r in st}); ds = sorted({r["d"] for r in st})
        starts = sorted(float(r["start"]) for r in st)
        gaps = [b - a for a, b in zip(starts, starts[1:])]
        rows.append({"campaign": c.name, "run": rd.name, "block": p.get("block"), "type": p.get("type"), "variant": p.get("variant"),
                     "topology": p.get("topology"), "aqm": p.get("aqm"), "cc": sorted(ccs), "dur": p.get("duration_s"),
                     "n_clients": len(clients), "shaped": shaped, "n_shaped": len(shaped), "kinds": dict(kinds), "targets": dict(tg),
                     "u": us, "d": ds, "gap_med": sorted(gaps)[len(gaps) // 2] if gaps else None, "point": p.get("point"), "s": p.get("s"), "U": p.get("U"),
                     "bg": p.get("bg_mode"), "in546": rd.name in det546 or f"{c.name}:{rd.name}" in det546, "dev": rd.name in dev and "v4-K3" not in c.name and "K2" not in c.name or (rd.name in dev),
                     "ho": rd.name in ho})
json.dump(rows, open(SP / "scen-rows.json", "w"))
print(len(rows), Counter(r["campaign"] for r in rows))
print("546 matched", sum(r["in546"] for r in rows), "dev", sum(r["run"] in dev for r in rows), "ho", sum(r["run"] in ho for r in rows))

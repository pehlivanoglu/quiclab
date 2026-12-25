#!/usr/bin/env python3
"""Bring finished runs up to the code of 2026-12-24 without running them again (user, 2026-12-22).

    python3 scripts/rematch.py <campaign dir> [--jobs N] [--write]

Per run: (1) the sender match rates of gtq-health.csv (<iface>.match.<sub>, match_rate_min) from the hop-by-hop
matching (router_trace.match_run); (2) v3-checks.json: check 6 (phase) reported instead of failed. Nothing else in
the two files changes. Without --write it only prints. The first --write keeps the old files as *.before-rematch.
GT-Q is not computed here (scripts/gtq.py score <run>).
"""
import argparse
import csv
import json
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]


def keep_old(path: Path) -> None:
    old = path.with_name(path.name + ".before-rematch")
    if not old.exists():
        shutil.copy2(path, old)


def one(rd: Path, write: bool) -> str:
    import det_eval
    import gtq
    import v3_gate
    from quiclab import router_trace as rt
    run = det_eval.Run(rd)
    ips = gtq.loopbacks(run)
    flows = {}
    for sid, sub in run.topology["subscribers"].items():
        pub = sub.get("connects_to", run.pub)
        flows[sid] = (pub, ips[pub], ips[sid])
    match = rt.match_run(rd, rt.trace_tables(rd, [i for i, _, _ in gtq.traced(run)]), flows)
    new = {f"{iface}.match.{sid}": round(m["rate"], 4) for (iface, sid), m in match.items()}
    health = rd / rt.HEALTH_FILE
    rows = list(csv.DictReader(health.open()))
    old = {r["key"]: float(r["value"]) for r in rows if ".match." in r["key"]}
    if set(old) != set(new):
        return f"{rd.name}: NOT CHANGED, flows differ from the health file: {sorted(set(old) ^ set(new))[:4]}"
    low = min(new.values())
    for r in rows:
        r["value"] = new.get(r["key"], low if r["key"] == "match_rate_min" else r["value"])
    checks = rd / "v3-checks.json"
    res = json.loads(checks.read_text())
    phase = res.get("6_phase", {})
    changed = phase.get("ok") is False and "peak_over_median" in phase
    if changed:
        phase.update(ok=True, reported=f"peak over {v3_gate.PEAK_FACTOR:g} x the median near the GOP or frame rate")
    if write:
        keep_old(health)
        rt._write_rows(health, rows)
        if changed:
            keep_old(checks)
            checks.write_text(json.dumps(res, indent=1, default=str))
    bad = sorted(k for k, v in new.items() if v < rt.MATCH_TRUST)
    return (f"{rd.name}: match min {min(old.values()):.4f} -> {low:.4f}; below {rt.MATCH_TRUST}: "
            f"{sum(v < rt.MATCH_TRUST for v in old.values())} -> {len(bad)} {' '.join(bad[:4])}"
            f"{'; check 6 -> reported' if changed else ''}")


def guarded(args) -> str:
    try:
        return one(*args)
    except Exception as e:  # noqa: BLE001  (one broken run must not stop the batch)
        return f"{args[0].name}: FAILED {e!r}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("campaign", type=Path)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--only", default="", help="comma-separated substrings of run names")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    runs = [p.parent for p in sorted(a.campaign.glob("*/v3-checks.json"))
            if not a.only or any(x in p.parent.name for x in a.only.split(","))]
    print(f"{len(runs)} runs, {'WRITING' if a.write else 'dry run'}", flush=True)
    with ProcessPoolExecutor(a.jobs) as ex:
        for text in ex.map(guarded, [(r, a.write) for r in runs]):
            print(text, flush=True)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""B4 run list: usable emulation runs (inventory rule, reports/inventory-2026-11-26/scripts/tables.py usable())
outside the 546 detector list, by variation family of the user note 2026-11-26. -> B4/runs.json"""
import csv
import json
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
INV = HERE.parents[1] / "inventory-2026-11-26"
R = list(csv.DictReader(open(INV / "runs-emulation.csv")))


def fam(r):
    return "smoke" if "smoke" in r["campaign"] or "pinfix" in r["campaign"] else r["campaign"].split("_", 2)[-1]


def gate(r):
    return r["block"] == "GATE" or ("_v3" in r["campaign"] and r["block"] in ("G1", "G2", "G3"))


REPL = {r["name"] for r in R if "rerun" in r["campaign"]}


def usable(r):
    return (r["manifest_status"] in ("done", "not in manifest") and r["raw_logs"] == "complete" and not gate(r)
            and fam(r) != "smoke" and not (r["rerun"] and "rerun" not in r["campaign"] and r["name"] in REPL))


def family(r):
    """First matching family (order of the note); None = not asked."""
    if r["aqm"] == "cake":
        return None
    if "K5" in r["campaign"]:
        return "K5 sender queue / adaptation"
    if r["type"] == "fbcross":
        return "share s (fbcross)"
    if r["U"] and abs(float(r["U"]) - 0.85) < 1e-9:
        return "load U 0.85"
    if r["ip_ratio"].startswith("1.2"):
        return "I/P 1.2"
    if r["type"] in ("nloss", "neglossh") or (r["random_loss"] not in ("", "0", "none", "no")):
        return "random loss"
    if r["cc"].startswith("copa"):
        return "Copa"
    if r["type"] in ("sstress", "fbload", "fblag", "fbscale", "fbcold", "spersist", "sbnsb"):
        return "surge level / duration / persistent / bursty-mixed background"
    return None


if __name__ == "__main__":
    out, c, skip = [], Counter(), Counter()
    for r in R:
        if not usable(r) or "detector546" in r["lists"]:
            continue
        f = family(r)
        if f is None:
            skip[(r["type"], r["aqm"])] += 1
            continue
        c[f] += 1
        out.append({"run": r["name"], "campaign": r["campaign"], "path": r["paths"], "family": f, "type": r["type"],
                    "variant": r["variant"], "aqm": r["aqm"], "cc": r["cc"], "s": r["s"], "U": r["U"],
                    "ip_ratio": r["ip_ratio"], "sender_queue_ms": r["sender_queue_ms"], "adaptation": r["adaptation"],
                    "bg_mode": r["bg_mode"], "stim_u": r["stim_u"], "stim_d_s": r["stim_d_s"], "random_loss": r["random_loss"],
                    "checks_failed": r["checks_failed"], "where": r["where"]})
    (HERE / "runs.json").write_text(json.dumps(out, indent=0))
    for k, v in c.items():
        print(v, k)
    print("not asked:", sum(skip.values()), skip.most_common(12))

#!/usr/bin/env python3
"""Why the readers improve on the delay matrix although it has more wrong entries (user 2026-11-22, items 2a, 2b, 4).
Reads dm-feat2.jsonl (dmatrix.py), the npr-step0b rows and the step-B rows; read-only. Settings D1-D3 are provisional.

    dm_rates.py   -> dm-rates.md, het-rates-D1.json / -D2 / -D3 / -alarm.json (pools for the synthetic test, item 2c)

Labels for scoring only:
  event type: from the event's 'hot' truth sets: "one leaf hot", "several leaves hot" (two or more leaf sets, no upper
    set), "upstream hot" (some non-leaf set hot), "none hot".
  member = the client is in a hot truth set of the event.
  non-member, split by the combined view (stimulus S and the client's own GT-Q episode Q, as het2.py / views.py):
    "non-member, S" = a plan stimulus on a truth set holding the client overlaps [t0, close] (congested by the plan
      although not in the event's hot list), "non-member, Q only" = no stimulus, but a forward GT-Q episode of the
      client overlaps [t0, span end of the setting] (FLAG: any GT-Q episode; GT-Q fragments into short episodes),
    "non-member, calm" = neither. Only a calm non-member marked 1 is counted as a wrong 1.
Per-client rates (2b): for each client and setting, member->0 = member events marked 0 / member events with a mark;
calm non-member->1 likewise; NA = NA marks / all its events. Concentration: share of all wrong marks that the 10 %
of clients with the most wrong marks hold.
Pools for 2c (as het_rates.py): clients with >= 10 member and >= 10 calm-non-member events with a mark; m = member->0,
f = calm non-member->1, na = NA share.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path[:0] = [str(HERE), str(ROOT / "reports")]
import dm_eval as E  # noqa: E402
import het2  # noqa: E402

SETS = ("alarm", "D1", "D2", "D3")


def main():
    F = E.load_feat()
    rows = {json.loads(x)["run"]: json.loads(x) for x in
            (ROOT / "reports" / "npr-step0b-2026-11-17" / "rows.jsonl").read_text().splitlines() if x.strip()}
    sb = het2.stepb_index()
    rk = E.rates_of([rows[n] for n in F if n in rows])
    # cell -> label -> list of marks per setting
    cell = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    per_client = defaultdict(lambda: defaultdict(lambda: defaultdict(int)))
    for run, j in F.items():
        r = rows.get(run)
        if r is None or run not in sb:
            continue
        b = json.loads(sb[run])
        tr = r["truth"]
        stims = defaultdict(list)
        for st in b.get("stimuli", []):
            if st[2] in tr:
                for c in tr[st[2]]["members"]:
                    stims[c].append((st[0], st[1]))
        gq = {c: [(g["t0"], g["t1"]) for g in f.get("gtq", []) if g.get("dir", "forward") == "forward"]
              for c, f in b["flows"].items()}
        ev = r["cands"]["E1-0.5"]
        aqm = j.get("aqm")
        for e in j["events"]:
            E1 = ev[e["i"]]
            hot = [n for n in E1.get("hot", []) if n in tr]
            hl = [n for n in hot if tr[n]["level"] == "leaf"]
            etype = ("upstream hot" if any(tr[n]["level"] != "leaf" for n in hot) else
                     "several leaves hot" if len(hl) >= 2 else "one leaf hot" if hl else "none hot")
            t0, cl = E1["t0"], E1["close"]
            for c, fc in e["c"].items():
                marks = {"alarm": fc["x"]}
                for s in ("D1", "D2", "D3"):
                    marks[s] = E.mark(fc, E.SETTINGS[s])
                if fc["member"]:
                    lab = "member"
                else:
                    S = het2.ovl(stims[c], t0, cl)
                    Q = het2.ovl(gq.get(c, []), t0, e["ends"]["alarm"])
                    lab = "non-member, S" if S else ("non-member, Q only" if Q else "non-member, calm")
                key = (etype, aqm, rk.get(run, {}).get(c))
                for s, m in marks.items():
                    cell[key][lab][s].append(m)
                    pc = per_client[(run, c)][s]
                    pc["n"] += 1
                    pc["na"] += m is None
                    if lab == "member" and m is not None:
                        pc["mem"] += 1
                        pc["mem0"] += m == 0
                    if lab == "non-member, calm" and m is not None:
                        pc["calm"] += 1
                        pc["calm1"] += m == 1
    L = ["# Delay matrix: wrong entries by event type, AQM, bitrate; per-client rates; PIE with the combined view "
         "(2026-11-22, PROVISIONAL)\n", __doc__.split("\n\n", 2)[2].strip() + "\n"]

    def shares(lst):
        o = [m for m in lst if m is not None]
        return (np.mean([m == 0 for m in o]) if o else None, np.mean([m == 1 for m in o]) if o else None,
                1 - len(o) / len(lst) if lst else None, len(lst))

    f2 = lambda v: "-" if v is None else f"{v:.2f}"  # noqa: E731
    # 2a by event type (all AQMs non-FQ pooled, then per AQM)
    for title, sel in (("non-FQ AQMs", lambda a: a not in ("fq_codel", "cake")), ("PIE only", lambda a: a == "pie"),
                       ("pfifo only", lambda a: a == "pfifo"), ("CoDel only", lambda a: a == "codel"),
                       ("fq_codel / cake", lambda a: a in ("fq_codel", "cake"))):
        L.append(f"## 2a / 4. {title}: share marked 0 (members) or 1 (non-members) by event type; NA in brackets; n\n")
        L.append("| event type | label | " + " | ".join(SETS) + " |")
        L.append("|---" * (2 + len(SETS)) + "|")
        agg = defaultdict(lambda: defaultdict(list))
        for (et, aqm, _), d in cell.items():
            if not sel(aqm):
                continue
            for lab, dd in d.items():
                for s, v in dd.items():
                    agg[(et, lab)][s] += v
        for et in ("one leaf hot", "several leaves hot", "upstream hot", "none hot"):
            for lab in ("member", "non-member, S", "non-member, Q only", "non-member, calm"):
                d = agg.get((et, lab))
                if not d:
                    continue
                cells = []
                for s in SETS:
                    m0, m1, na, n = shares(d[s])
                    v = m0 if lab == "member" else m1
                    cells.append(f"{f2(v)} ({f2(na)}; n {n})")
                L.append(f"| {et} | {lab} | " + " | ".join(cells) + " |")
        L.append("")
    # 2a by bitrate, non-FQ, one-leaf events
    L.append("## 2a. By client bitrate, non-FQ AQMs, all event types: member->0 / calm non-member->1 (NA of members)\n")
    L.append("| bitrate kb/s | " + " | ".join(SETS) + " |")
    L.append("|---" * (1 + len(SETS)) + "|")
    byr = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for (et, aqm, rate), d in cell.items():
        if aqm in ("fq_codel", "cake"):
            continue
        for lab, dd in d.items():
            for s, v in dd.items():
                byr[rate][lab][s] += v
    for rate in sorted(byr, key=lambda z: (z is None, z)):
        cells = []
        for s in SETS:
            a = shares(byr[rate]["member"][s])
            b_ = shares(byr[rate]["non-member, calm"][s])
            cells.append(f"{f2(a[0])} / {f2(b_[1])} ({f2(a[2])})")
        L.append(f"| {rate} | " + " | ".join(cells) + " |")
    L.append("")
    # 2b per-client rates and concentration
    L.append("## 2b. Per-client rates (clients with >= 10 member and >= 10 calm-non-member events with a mark)\n")
    L.append("| setting | clients | member->0 p50 / p90 / max | calm non-member->1 p50 / p90 / max | NA p50 / p90 | "
             "wrong marks held by the worst 10 % of clients |")
    L.append("|---" * 6 + "|")
    for s in SETS:
        P = []
        for (run, c), d in per_client.items():
            x = d[s]
            if x["mem"] >= 10 and x["calm"] >= 10:
                P.append({"run": run, "client": c, "m": x["mem0"] / x["mem"], "f": x["calm1"] / x["calm"],
                          "na": x["na"] / x["n"], "wrong": x["mem0"] + x["calm1"], "rate_kbps": rk.get(run, {}).get(c)})
        E.out(f"het-rates-{s}.json").write_text(json.dumps(P))
        if not P:
            continue
        w = np.sort([p["wrong"] for p in P])[::-1]
        top = w[: max(1, len(w) // 10)].sum() / max(w.sum(), 1)
        q = lambda v: " / ".join(f"{np.percentile(v, p):.3f}" for p in (50, 90)) + f" / {max(v):.3f}"  # noqa: E731
        L.append(f"| {s} | {len(P)} | {q([p['m'] for p in P])} | {q([p['f'] for p in P])} | "
                 f"{np.percentile([p['na'] for p in P], 50):.3f} / {np.percentile([p['na'] for p in P], 90):.3f} | "
                 f"{top:.2f} |")
    L.append("")
    E.out("dm-rates.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()

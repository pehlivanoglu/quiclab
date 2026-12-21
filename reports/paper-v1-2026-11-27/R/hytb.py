#!/usr/bin/env python3
"""hytb (block L8, the TEACUP set-up of Hayes et al.): why groups are not exact at the end (answer after the restart,
item 6). Reading only: the frozen GroupingV2 replayed on the rebuilt n = 6 event lists (seconds per run), the plan
windows, and the rows with the end-of-run entry for the baselines. No new runs.

Per leaf: size, own events, the events after which the leaf was exact, the reported groups at the end (which leaf each
client comes from, clients outside), late alarms, clients never marked. Per run: merges made / withdrawn, events while a
plan window is open on the shared upstream link (the set of clients sharing a bottleneck is then the whole tree).

    hytb.py   -> R/hytb.json, R/hytb.md
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "S2B"), str(P1 / "S2C"), str(P1 / "S2E"), str(P1 / "C8"), str(P1)]
import s2b  # noqa: E402  (sets every path)
import s2e as E  # noqa: E402

ROOT = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
BASE = [("v2", "ours"), ("dcw", "DCW"), ("hayes", "Hayes et al. (corrected)"), ("rfc8382", "RFC 8382 SBD (corrected)")]


def items():
    paths = s2b.emu_paths()
    out = []
    for x in open(s2b.BUILD6):
        m = json.loads(x)
        if "hytb" in m["run"] and "error" not in m:
            p, s = paths[m["run"]]
            out.append((s, "v3 n6", m["run"], m["cache"], p))
    return sorted(out, key=lambda i: i[2])


def one(item):
    import cread
    import c8
    import grouping_v2 as V2
    import t1b_q5 as Q5
    sset, det, run, cache, path = item
    d, own = Q5.plan_own(item)
    clients, marks, events = d["clients"], d["marks"], d["events"]
    leaves = {n: set(m) for n, m in d["leaves"].items()}
    leaf_of = {c: n for n, m in leaves.items() for c in m}
    egress = cread.run_meta(path)[4]
    W, _ = c8.windows(path, egress)
    hc = {e["hop"]: frozenset(e["clients"]) for e in egress}
    upper = {h for h, c in hc.items() if sum(1 for m in leaves.values() if m and m <= c) >= 2}
    G = V2.GroupingV2(clients)
    Rd = G.R
    exact_after = defaultdict(list)
    own_idx = defaultdict(list)
    prev_pairs, made, withdrawn = set(), 0, 0
    up_ev = both_marked = 0
    late = Counter()
    marked_ever = Counter()
    groups = placed = None
    for i, (ins, outs, na) in enumerate(marks):
        groups, placed = G.add(set(ins), set(outs), set(na))
        for c in ins:
            marked_ever[c] += 1
        for n, m in leaves.items():
            if any(set(g) == m for g in groups):
                exact_after[n].append(i + 1)
        for n in own[i]:
            own_idx[n].append(i + 1)
        pairs = set()
        for g in groups:
            bs = sorted({Rd.of[c] for c in g if c in Rd.of})
            pairs |= {(bs[a], bs[b]) for a in range(len(bs)) for b in range(a + 1, len(bs))}
        made += len(pairs - prev_pairs)
        withdrawn += len(prev_pairs - pairs)
        prev_pairs = pairs
        t0 = events[i][0]
        if any(h in upper and s_ <= t0 <= e_ + 0.5 for s_, e_, h in W):
            up_ev += 1
        if sum(1 for m in leaves.values() if m & set(ins)) >= 2:
            both_marked += 1
        if i + 1 < len(marks) and events[i + 1][0] - events[i][1] <= 1.5:
            for n in own[i]:
                for c in leaves.get(n, ()):
                    if c in outs and c in marks[i + 1][0]:
                        late[n] += 1
    up_windows = sum(1 for _s, _e, h in W if h in upper)
    leaf_windows = Counter(h for _s, _e, h in W if h not in upper)
    res = {"run": run, "events": len(events), "clients": len(clients), "merges_made": made, "merges_withdrawn": withdrawn,
           "events_in_up_window": up_ev, "events_marking_both_leaves": both_marked, "up_windows": up_windows,
           "leaf_windows": dict(leaf_windows), "leaves": {}}
    for n, m in leaves.items():
        if len(m) < 2:
            continue
        rep = []
        for g in groups:
            g = set(g)
            if g & m:
                rep.append({"size": len(g), "from": dict(Counter(leaf_of.get(c, "none") for c in g))})
        outside = sorted(c for c in m if not any(c in g for g in groups))
        ex = exact_after[n]
        res["leaves"][n] = {"size": len(m), "own_events": len(own_idx[n]), "own_event_idx": own_idx[n],
                            "exact_at_end": bool(ex and ex[-1] == len(events)), "exact_events": len(ex),
                            "last_exact_after_event": ex[-1] if ex else None,
                            "exact_at_own_events": sum(1 for k in own_idx[n] if k in ex),
                            "end_groups": rep, "outside_at_end": outside,
                            "never_marked": sorted(c for c in m if marked_ever[c] == 0), "late_alarms": late[n]}
    return res


def main():
    its = items()
    R = [one(i) for i in its]
    rows = {r["run"]: r for r in map(json.loads, (ROOT / "s2c" / "rows-emu-end.jsonl").read_text().splitlines())
            if "hytb" in r.get("run", "") and "error" not in r}
    L = [f"Runs: {len(R)}; rows with the end entry: {len(rows)}.", "",
         "| run | events | events in an upstream window | events marking both leaves | merges made / withdrawn | leaf | own events | exact at the end | last exact after event | exact at own events | end groups (size: clients by leaf) | outside at the end | late alarms | never marked |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    check = []
    for r in R:
        for n, x in sorted(r["leaves"].items()):
            eg = "; ".join(f"{g['size']}: " + ", ".join(f"{k} {v}" for k, v in sorted(g["from"].items())) for g in x["end_groups"]) or "-"
            L.append(f"| {r['run']} | {r['events']} | {r['events_in_up_window']} | {r['events_marking_both_leaves']} | "
                     f"{r['merges_made']} / {r['merges_withdrawn']} | {n} | {x['own_events']} | {'yes' if x['exact_at_end'] else 'no'} | "
                     f"{x['last_exact_after_event'] or 'never'} | {x['exact_at_own_events']} / {x['own_events']} | {eg} | "
                     f"{len(x['outside_at_end'])} | {x['late_alarms']} | {len(x['never_marked'])} |")
        fr = rows.get(r["run"], {}).get("methods", {}).get("v2", {}).get("frag", {})
        check.append((r["run"], sum(x["exact_at_end"] for x in r["leaves"].values()), fr.get("exact")))
    L += ["", "Replay against the rows (exact leaves at the end, replay / rows v2 frag): " +
          ", ".join(f"{a.split('-L8-')[1]} {b}/{c}" for a, b, c in check), "",
          "| method | runs | F1 (end of run) | ARI a (end of run) | exact at the end | F1 (each leaf's last own event) | ARI a (same) |",
          "|---|---|---|---|---|---|---|"]
    rs = list(rows.values())
    for m, lab in BASE:
        e, k = E.cells(rs, m, 0), E.cells(rs, m, None)
        L.append(f"| {lab} | {len(rs)} | {e['F1']:.3f} | {e['ARI']:.3f} | {e['exact']} / {e['leaves']} | {k['F1']:.3f} | {k['ARI']:.3f} |")
    (HERE / "hytb.json").write_text(json.dumps(R, indent=1))
    (HERE / "hytb.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()

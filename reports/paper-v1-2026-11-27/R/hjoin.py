#!/usr/bin/env python3
"""hjoin (HO-K2-v4-N7-hjoin-def-{codel,pfifo}, 4 runs, 8 leaves): what is reported at each leaf's last own event, and
whether any event tells the two leaves apart. Reading only: the frozen GroupingV2 replayed on the rebuilt n = 6 event
lists (seconds per run), the plan windows (c8.windows), and the rows with the end entry for DCW.

    hjoin.py   -> R/hjoin.md, R/hjoin.json
"""
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(HERE), str(P1 / "S2B"), str(P1 / "S2C"), str(P1 / "C8"), str(P1)]
import s2b  # noqa: E402

ROOT = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")


def items():
    paths = s2b.emu_paths()
    out = []
    for x in open(s2b.BUILD6):
        m = json.loads(x)
        if "-hjoin-" in m["run"] and "error" not in m:
            p, s = paths[m["run"]]
            out.append((s, "v3 n6", m["run"], m["cache"], p))
    return sorted(out, key=lambda i: i[2])


def describe(groups, m, leaf_of):
    rep = []
    for g in groups:
        g = set(g)
        if g & m:
            rep.append(f"{len(g)}: " + ", ".join(f"{k} {v}" for k, v in sorted(Counter(leaf_of.get(c, 'none') for c in g).items())))
    out = [c for c in m if not any(c in g for g in groups)]
    return rep, out


def one(item):
    import cread
    import c8
    import grouping_v2 as V2
    import t1b_q5 as Q5
    sset, det, run, cache, path = item
    d, own = Q5.plan_own(item)
    marks, events = d["marks"], d["events"]
    leaves = {n: set(m) for n, m in d["leaves"].items()}
    leaf_of = {c: n for n, m in leaves.items() for c in m}
    egress = cread.run_meta(path)[4]
    W, _ = c8.windows(path, egress)
    hc = {e["hop"]: frozenset(e["clients"]) for e in egress}
    last_own = {n: max((i for i, o in enumerate(own) if n in o), default=None) for n in leaves}
    G = V2.GroupingV2(d["clients"])
    at_last = {}
    comp = Counter()
    for i, (ins, outs, na) in enumerate(marks):
        groups, placed = G.add(set(ins), set(outs), set(na))
        hit = {n for n, m in leaves.items() if m & set(ins)}
        comp["marks " + (" + ".join(sorted(hit)) if hit else "none")] += 1
        comp["own event of " + (" + ".join(sorted(own[i])) if own[i] else "no leaf")] += 1
        for n, k in last_own.items():
            if k == i:
                rep, out = describe([g for g in groups if len(g) >= 1], leaves[n], leaf_of)
                at_last[n] = {"event": i + 1, "groups": rep, "outside_or_alone": sorted(out),
                              "exact": any(set(g) == leaves[n] for g in groups)}
    win = Counter()
    for s_, e_, h in W:
        win[h] += 1
    leaf_hop = {n: min((h for h, c in hc.items() if m <= c), key=lambda h: len(hc[h])) for n, m in leaves.items()}
    return {"run": run, "events": len(events), "leaf_hop": leaf_hop, "windows_per_hop": dict(win),
            "event_composition": dict(comp), "at_last_own": at_last}


def main():
    R = [one(i) for i in items()]
    rows = {r["run"]: r for r in map(json.loads, (ROOT / "s2c" / "rows-emu-end.jsonl").read_text().splitlines())
            if "-hjoin-" in r.get("run", "")}
    L = []
    for r in R:
        L += [f"### {r['run']} ({r['events']} events)", "",
              f"Plan windows per hop: {r['windows_per_hop']}; leaf hops: {r['leaf_hop']}.",
              "Events by the leaves of their marked clients: " +
              ", ".join(f"{k} {v}" for k, v in sorted(r["event_composition"].items()) if k.startswith("marks")) + ".",
              "Events by the plan rule: " +
              ", ".join(f"{k} {v}" for k, v in sorted(r["event_composition"].items()) if k.startswith("own")) + ".", "",
              "| leaf | last own event | ours: groups holding the leaf's clients (size: clients by leaf) | not in a group of >= 2 | ours exact | ours rp / pp | DCW exact | DCW rp / pp |",
              "|---|---|---|---|---|---|---|---|"]
        row = rows.get(r["run"], {}).get("methods", {})
        for n, x in sorted(r["at_last_own"].items()):
            def snap(m):
                s = row.get(m, {}).get("ownsnap", {}).get(n, {})
                own = [int(k) for k in s if k != "0"]
                return s[str(max(own))] if own else None
            o, dc = snap("v2"), snap("dcw")
            single = [g for g in x["groups"] if g.startswith("1:")]
            L.append(f"| {n} | {x['event']} | {'; '.join(g for g in x['groups'] if not g.startswith('1:')) or '-'} | "
                     f"{len(single) + len(x['outside_or_alone'])} | {o[0] if o else '-'} | "
                     f"{o[1]:.2f} / {o[2]:.2f} | {dc[0] if dc else '-'} | " + (f"{dc[1]:.2f} / {dc[2]:.2f}" if dc else "-") + " |")
        L.append("")
    (HERE / "hjoin.json").write_text(json.dumps(R, indent=1))
    (HERE / "hjoin.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()

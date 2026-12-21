#!/usr/bin/env python3
"""Event truth with the event window (user 2026-11-23 item 1). Read-only on runs; output refine/vote4/truthw.md.

    truthw.py [--jobs N]

Two truth rules for the members of an event, side by side:
  t0      (present rule) the clients of the nodes congested at t0 (emulation: the event's plan 'hot' list;
          simulation: plan windows with start <= t0 <= end + 0.5 s);
  window  the t0 rule plus the clients of every node whose own congestion starts inside the event window
          (t0 < start <= t0 + 0.5 s).
Used for the wrong-mark rates (member marked 0 / other client marked 1 / NA, by leaf size and event type) and for the
event-type split (one leaf hot / several leaves hot / upper node hot).
Joint onsets: an event 'joins two or more leaves whose congestion starts within 0.5 s of each other' when, among the
leaf-target plan windows active in it (window rule; congestion of an upper node is one link, not counted), two start
within 0.5 s of each other.
At 3 events per minute (estimate from the plan, FLAG): the leaf onsets of the plan are grouped into onset clusters
(starts within 0.5 s); 'designed' = clusters in which two leaves start within 0.01 s (planned concurrent windows).
With the same leaves and the same designed share d, onsets placed at random at 3 clusters per minute (0.05 / s)
coincide with another one within +-0.5 s with probability 1 - exp(-0.05 x 1 s) = 4.9 %; estimate = d + (1 - d) x 4.9 %.
The same model at the run's own cluster rate is given next to the measured share as a check.
"""
import json
import math
import os
import sys
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
os.environ.setdefault("DM_INPUT", "f1")
import refine_eval as RE  # noqa: E402

ROOT = HERE.parents[3]
OUT = HERE / "refine" / os.environ.get("TRUTHW_OUT", "vote4")
VERS = tuple(os.environ.get("TRUTHW_VERS", "b,c-D3,c2-D3,c2-D1,c2-D2").split(","))
SIZE = ((1, 1, "1"), (2, 4, "2-4"), (5, 12, "5-12"), (13, 40, "13-40"), (41, 100, "41-100"), (101, 10 ** 9, ">100"))


def ev_type(nodes, leaves):
    if not nodes:
        return "none"
    if any(n not in leaves for n in nodes):
        return "upper node hot"
    return "one leaf hot" if len(nodes) == 1 else "several leaves hot"


def count(clients, marks, members, nodes, leaves):
    leaf_of = {c: n for n, m in leaves.items() for c in m}
    out = {}
    for ver in VERS:
        d = defaultdict(lambda: [0] * 6)
        for i, (ins, outs, na) in enumerate(marks[ver]):
            mem, t = members(i), ev_type(nodes(i), leaves)
            for c in clients:
                n = leaf_of.get(c)
                sz = len(leaves[n]) if n else 1
                b = next(lab for lo, hi, lab in SIZE if lo <= sz <= hi)
                k = (0 if c in outs else 1 if c in na else 2) if c in mem else (3 if c in ins else 4 if c in na else 5)
                d[f"{t}|{b}"][k] += 1
        out[ver] = dict(d)
    return out


def onsets(starts_by_leaf, t_end):
    """plan onset clusters (starts within 0.5 s), designed share, cluster rate."""
    st = sorted((s, n) for n, ss in starts_by_leaf.items() for s in ss)
    cl, cur = [], []
    for s, n in st:
        if cur and s - cur[-1][0] > 0.5:
            cl.append(cur)
            cur = []
        cur.append((s, n))
    if cur:
        cl.append(cur)
    multi = [c for c in cl if len({n for _, n in c}) >= 2]
    designed = [c for c in multi if any(abs(a[0] - b[0]) <= 0.01 and a[1] != b[1] for a in c for b in c)]
    return {"clusters": len(cl), "multi": len(multi), "designed": len(designed), "rate": len(cl) / t_end if t_end else 0}


def joint(i_nodes_windows):
    starts = sorted(i_nodes_windows)
    return any(abs(a[0] - b[0]) <= 0.5 and a[1] != b[1] for k, a in enumerate(starts) for b in starts[k + 1:])


def emu_part(args):
    line, jline, sbline = args
    r = json.loads(line)
    j = json.loads(jline) if jline else None
    sb = json.loads(sbline) if sbline else {"stimuli": [], "duration": 0}
    tr = r["truth"]
    clients = set(r["clients"])
    leaves = {n: set(v["members"]) for n, v in tr.items() if v["level"] == "leaf"}
    ev = r["cands"]["E1-0.5"]
    spans = {}
    for c in r["clients"]:
        sp = sb.get("flows", {}).get(c, {}).get("spans", [])
        spans[c] = json.loads(sp) if isinstance(sp, str) else sp
    marks = {v: RE.emu_marks(r, j, v, spans) for v in VERS}
    stim = [(float(s[0]), float(s[1]), s[2]) for s in sb["stimuli"] if s[2] in tr]
    res = {"run": r["run"], "set": "emu", "events": len(ev)}
    for rule in ("t0", "window"):
        def nodes(i, rule=rule):
            e = ev[i]
            ns = {h for h in e.get("hot", []) if h in tr}
            if rule == "window":
                ns |= {t for s, en, t in stim if e["t0"] < s <= e["t0"] + 0.5}
            return ns

        def members(i, nodes=nodes):
            m = set()
            for n in nodes(i):
                m |= set(tr[n]["members"])
            return m & clients
        res[rule] = count(list(r["clients"]), marks, members, nodes, leaves)
        res[f"type_{rule}"] = dict(__import__("collections").Counter(ev_type(nodes(i), leaves) for i in range(len(ev))))
    jn = 0
    for e in ev:
        act = [(s, t) for s, en, t in stim if t in leaves and s <= e["t0"] + 0.5 and en + 0.5 >= e["t0"]]
        jn += joint(act)
    res["joint"] = jn
    sbl = defaultdict(list)
    for s, en, t in stim:
        if t in leaves:
            sbl[t].append(s)
    res["onsets"] = onsets(sbl, float(sb.get("duration") or 0))
    return res


def sim_part(rd):
    import sim_groups as SG
    rd = Path(rd)
    clients, events, leaves, hot, own, marks = RE.sim_inputs(rd)
    w = json.loads(SG.read_text(rd / "grouping" / "windows.json"))
    cs = set(clients)
    res = {"run": rd.name, "set": "sim", "clients": len(clients), "events": len(events)}
    for rule in ("t0", "window"):
        def nodes(i, rule=rule):
            t0 = events[i]["t0"]
            ns = {x["target"] for x in w if x["start"] <= t0 <= x["end"] + 0.5}
            if rule == "window":
                ns |= {x["target"] for x in w if t0 < x["start"] <= t0 + 0.5}
            return {n for n in ns if n == "up" or n in leaves}

        def members(i, nodes=nodes):
            ns = nodes(i)
            return set(cs) if "up" in ns else set().union(*[leaves[n] for n in ns]) if ns else set()
        res[rule] = count(clients, marks, members, nodes, leaves)
        res[f"type_{rule}"] = dict(__import__("collections").Counter(ev_type(nodes(i), leaves) for i in range(len(events))))
    jn = 0
    for e in events:
        act = [(x["start"], x["target"]) for x in w if x["target"] in leaves and x["start"] <= e["t0"] + 0.5
               and x["end"] + 0.5 >= e["t0"]]
        jn += joint(act)
    res["joint"] = jn
    sbl = defaultdict(list)
    for x in w:
        if x["target"] in leaves:
            sbl[x["target"]].append(x["start"])
    res["onsets"] = onsets(sbl, max((x["end"] for x in w), default=600.0))
    return res


def report(rows):
    def dset(r):
        if r["set"] == "emu":
            return "emulation, 77 multi-leaf runs"
        return f"simulation, {r['clients']} clients"
    L = ["# Event truth with the event window (user 2026-11-23 item 1)\n", __doc__.split("\n\n", 2)[2].strip() + "\n"]
    sets = defaultdict(list)
    for r in rows:
        sets[dset(r)].append(r)
    L += ["## Joint onsets and the 3-per-minute estimate\n",
          "| data set | runs | events | events joining >= 2 leaves starting within 0.5 s (share) | plan onset clusters per minute | "
          "clusters with >= 2 leaves (share) | of which designed (same start) | model at the run's rate (check) | "
          "estimate at 3 events per minute |", "|---|---|---|---|---|---|---|---|---|"]
    for name in sorted(sets):
        R = sets[name]
        ev = sum(r["events"] for r in R)
        jn = sum(r["joint"] for r in R)
        cl = sum(r["onsets"]["clusters"] for r in R)
        mu = sum(r["onsets"]["multi"] for r in R)
        de = sum(r["onsets"]["designed"] for r in R)
        rate = sum(r["onsets"]["rate"] for r in R) / len(R)
        d = de / cl if cl else 0
        chk = d + (1 - d) * (1 - math.exp(-rate * 1.0))
        est = d + (1 - d) * (1 - math.exp(-0.05 * 1.0))
        L.append(f"| {name} | {len(R)} | {ev} | {jn} ({jn / max(ev, 1):.2f}) | {60 * rate:.1f} | {mu} ({mu / max(cl, 1):.2f}) | "
                 f"{de} ({d:.2f}) | {chk:.2f} | {est:.2f} |")
    L.append("")
    for name in sorted(sets):
        R = sets[name]
        L += [f"## {name}: event types, t0 rule vs window rule\n", "| event type | t0 rule | window rule |", "|---|---|---|"]
        tt = {rule: defaultdict(int) for rule in ("t0", "window")}
        for r in R:
            for rule in tt:
                for k, v in r[f"type_{rule}"].items():
                    tt[rule][k] += v
        for k in ("none", "one leaf hot", "several leaves hot", "upper node hot"):
            n0, n1 = tt["t0"].get(k, 0), tt["window"].get(k, 0)
            L.append(f"| {k} | {n0} ({n0 / max(sum(tt['t0'].values()), 1):.2f}) | {n1} ({n1 / max(sum(tt['window'].values()), 1):.2f}) |")
        L += ["", f"### {name}: wrong marks, t0 rule -> window rule\n",
              "Cell: member marked 0 ; other client marked 1 ; NA (shares), t0 rule -> window rule.\n",
              "| marks | event type (window rule) | " + " | ".join(f"leaf {b[2]}" for b in SIZE[1:]) + " |",
              "|---" * (2 + len(SIZE) - 1) + "|"]
        for ver in VERS:
            for typ in ("one leaf hot", "several leaves hot", "upper node hot"):
                cells = []
                for _, _, b in SIZE[1:]:
                    vv = []
                    for rule in ("t0", "window"):
                        v = [0] * 6
                        for r in R:
                            x = r[rule].get(ver, {}).get(f"{typ}|{b}")
                            if x:
                                v = [a + c for a, c in zip(v, x)]
                        vv.append(v)
                    if not any(sum(v) for v in vv):
                        cells.append("-")
                        continue
                    f = []
                    for v in vv:
                        m0, mn, m1, o1, on, o0 = v
                        mem, oth = m0 + mn + m1, o1 + on + o0
                        f.append(f"{m0 / max(mem, 1):.2f};{o1 / max(oth, 1):.3f};{(mn + on) / max(mem + oth, 1):.2f}")
                    cells.append(" -> ".join(f))
                L.append(f"| {ver} | {typ} | " + " | ".join(cells) + " |")
        L.append("")
    (OUT / "truthw.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:30]))


def main(jobs):
    import nprc_emu as NE
    import vote_eval as VE
    lines = NE.in_scope_multi()
    names = {json.loads(x)["run"] for x in lines}
    sb = VE.sb_lines(names)
    F = {json.loads(x)["run"]: x for x in (HERE / "dm-feat3.jsonl").read_text().splitlines() if x.strip()}
    f = OUT / "truthw-rows.jsonl"
    rows = [json.loads(x) for x in f.read_text().splitlines() if x.strip()] if f.exists() else []
    done = {r["run"] for r in rows}
    emu = [(x, F.get(json.loads(x)["run"]), sb.get(json.loads(x)["run"])) for x in lines if json.loads(x)["run"] not in done]
    sims = [str(p.parent.parent) for p in sorted((ROOT / "simulation" / "runs").rglob("qdelay-ticks.npz"))
            if p.parent.parent.name not in done]
    with Pool(jobs) as p, f.open("a") as fh:
        for res in list(p.imap_unordered(emu_part, emu)) + list(p.imap_unordered(sim_part, sims)):
            fh.write(json.dumps(res) + "\n")
            rows.append(res)
    report(rows)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "report":
        report([json.loads(x) for x in (OUT / "truthw-rows.jsonl").read_text().splitlines() if x.strip()])
    else:
        main(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)

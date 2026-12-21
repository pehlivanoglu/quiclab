#!/usr/bin/env python3
"""User 2026-11-23 items 4 and 5. Read-only on runs; output refine/vote4/diag.md (+ diag.json).

    diag1000.py diag   -> item 4 on the 1000-client run
    diag1000.py cost   -> item 5 (total cost in FlowBot's terms: processing time / wall time, in cores)

Item 4 (1000-client run sim-C-C3-uneven-n1000-pfifo-r1.a2):
  (a) clients marked 1 that are not members of the event's hot truth sets ('other clients marked 1'), for the alarm
      matrix (b), c-D3 and c2-D3: the time from the event's t0 to the nearest congestion window of the client's own
      leaf or of 'up' (plan windows): 'before' = a window ended before t0 (t0 - end), 'after' = a window starts after
      t0 (start - t0); next to the same for non-members marked 0 (baseline).
  (b) clients not placed at the end of the hard reader (c-D3 and c2-D3): leaf size, share of events in which the
      client was NA, member events of its leaf, against the placed clients.
Item 5: per component, CPU seconds / run seconds (600 s) = cores:
  detector = tick building from the per-ACK samples + the frozen CUSUM / alarm rule (scripts shadow_v2_step1 /
    step3 / step5, the offline Python implementation; measured on the existing per-ACK dumps and tick files of an
    emulation run, read-only, per client-second, then scaled to N clients x 600 s; FLAG: the per-ACK replay that
    produces the samples in the testbed is not counted, a live detector reads its ACKs directly);
  marks = the delay rule per event (vote_eval.sim_raw, D3, single reference) on the simulation run;
  hard reader = the measured per-event cost of the hard reader (refine/vote4 rows), c2-D3 marks.
"""
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import os  # noqa: E402
os.environ.setdefault("DM_INPUT", "f1")
import refine as RF  # noqa: E402
import refine_eval as RE  # noqa: E402

ROOT = HERE.parents[3]
OUT = HERE / "refine" / "vote4"
RUN1000 = ROOT / "simulation" / "runs" / "stageC-quic" / "quic-C3" / "sim-C-C3-uneven-n1000-pfifo-r1.a2"
BINS = ((0, 0.5), (0.5, 1), (1, 2), (2, 5), (5, 10), (10, 1e9))


def pct(x):
    x = np.asarray(x, float)
    return " / ".join(f"{np.percentile(x, p):.2g}" for p in (10, 50, 90)) if len(x) else "-"


def diag():
    import sim_groups as SG
    rd = RUN1000
    clients, events, leaves, hot, own, marks = RE.sim_inputs(rd)
    w = json.loads(SG.read_text(rd / "grouping" / "windows.json"))
    leaf_of = {c: n for n, m in leaves.items() for c in m}
    cs = set(clients)
    win = defaultdict(list)
    for x in w:
        for n in (leaves if x["target"] == "up" else [x["target"]]):
            win[n].append((x["start"], x["end"]))

    def members(i):
        return set(cs) if "up" in hot[i] else set().union(*[leaves[h] for h in own[i]]) if own[i] else set()

    def dist(c, t0):
        b = a = None
        for s, e in win[leaf_of[c]]:
            if e < t0:
                b = t0 - e if b is None else min(b, t0 - e)
            elif s > t0:
                a = s - t0 if a is None else min(a, s - t0)
            else:
                return ("inside", 0.0)
        if b is None and a is None:
            return ("none", None)
        return ("before", b) if a is None or (b is not None and b <= a) else ("after", a)
    L = [f"# Diagnostics on {rd.name} (user 2026-11-23 item 4)\n", "Item 4" + __doc__.split("Item 4")[1].split("Item 5:")[0].strip() + "\n"]
    res = {}
    for ver in ("b", "c-D3", "c2-D3"):
        M = marks[ver]
        cnt = {"1": Counter(), "0": Counter()}
        for i, e in enumerate(events):
            mem = members(i)
            ins, outs, na = M[i]
            for lab, S in (("1", ins), ("0", outs)):
                for c in S - mem:
                    side, d = dist(c, e["t0"])
                    if d is None:
                        cnt[lab][side] += 1
                        continue
                    if side == "inside":       # within the 0.5 s collar after the window end (members end at end+0.5)
                        cnt[lab]["inside / end collar"] += 1
                        continue
                    b = next(f"{lo:g}-{hi:g} s" if hi < 1e9 else f"> {lo:g} s" for lo, hi in BINS if lo <= d < hi)
                    cnt[lab][f"{side} {b}"] += 1
        res[ver] = {k: dict(v) for k, v in cnt.items()}
        L += [f"## (a) {'alarm (b)' if ver == 'b' else ver}: non-members by time to their own leaf's nearest congestion window\n",
              "'before x' = the leaf's window ended x s before t0; 'after x' = it starts x s after t0.\n",
              "| distance | non-members marked 1 (n, share) | non-members marked 0 (n, share) |", "|---|---|---|"]
        keys = ["inside / end collar"] + [f"{s} {lo:g}-{hi:g} s" if hi < 1e9 else f"{s} > {lo:g} s"
                                          for s in ("before", "after") for lo, hi in BINS] + ["none"]
        t1, t0_ = sum(cnt["1"].values()), sum(cnt["0"].values())
        for k in keys:
            a, b = cnt["1"].get(k, 0), cnt["0"].get(k, 0)
            if a or b:
                L.append(f"| {k} | {a} ({a / max(t1, 1):.3f}) | {b} ({b / max(t0_, 1):.3f}) |")
        L.append(f"| total | {t1} | {t0_} |\n")
    # (b) not placed at the end
    for ver in ("c-D3", "c2-D3"):
        M = marks[ver]
        R = RF.Refine(clients)
        na_n = Counter()
        lost_at = {}
        for i in range(len(events)):
            R.add(*M[i])
            for c in M[i][2]:
                na_n[c] += 1
            for c in R.pending:
                lost_at.setdefault(c, i)
            for c in list(lost_at):
                if c not in R.pending:
                    lost_at.pop(c)
        unpl = set(R.pending)
        mev = Counter()
        for i in range(len(events)):
            mem = members(i)
            for n, m in leaves.items():
                if m <= mem:
                    mev[n] += 1
        def stats(S):
            sz = [len(leaves[leaf_of[c]]) for c in S]
            na = [na_n[c] / len(events) for c in S]
            me = [mev[leaf_of[c]] for c in S]
            return len(S), pct(sz), pct(na), pct(me)
        L += [f"## (b) hard reader, {ver}: clients not placed at the end\n",
              "| clients | n | leaf size p10 / p50 / p90 | share of events NA p10 / p50 / p90 | member events of its leaf p10 / p50 / p90 |",
              "|---|---|---|---|---|"]
        for lab, S in (("not placed", unpl), ("placed", cs - unpl)):
            n, a, b, c_ = stats(S)
            L.append(f"| {lab} | {n} | {a} | {b} | {c_} |")
        by = Counter(leaf_of[c] for c in unpl)
        L.append("\nNot placed by leaf (leaf: not placed / size): " + ", ".join(
            f"{n}: {by[n]}/{len(leaves[n])}" for n in sorted(leaves, key=lambda n: -len(leaves[n]))) + "\n")
        when = [lost_at[c] + 1 for c in unpl if c in lost_at]
        L.append(f"Event at which they last became not placed: p10 / p50 / p90 {pct(when)} (of {len(events)} events).\n")
        res[f"unplaced-{ver}"] = {"n": len(unpl), "by_leaf": dict(by)}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "diag.md").write_text("\n".join(L) + "\n")
    (OUT / "diag.json").write_text(json.dumps(res))
    print("\n".join(L))


def cost():
    sys.path.insert(0, str(ROOT / "scripts"))
    import det_eval as d
    import shadow_v2_frozen as F
    import shadow_v2_step1 as s1
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    rd = ROOT / ".runs" / "2026-11-14_1818_v3" / "v3-C1b-calm-split4-pfifo-r2"
    run = d.Run(rd)
    fit = F.FROZEN["OWD"]
    s3.FLOORS.clear()
    s3.FLOORS.update(fit["floors"])
    s3.FIXED_STATS.clear()
    s3.FIXED_STATS.update(fit["stats"])
    label = F.LABEL["v2"] + " +hold gate:level+cap"
    tick_dir = rd / "shadow-v2" / "ticks-frozen-owd"
    dump = rd / "shadow-v2" / "v1-samples-owd"
    T = s1.tick_s(run)
    cpu_tick = cpu_det = dur = 0.0
    flows = 0
    no_truth = np.zeros(1, dtype=int)
    for s in run.subs:
        f = tick_dir / f"{s}.csv"
        if not f.exists():
            continue
        rate = run.topology["subscribers"][s]["rate_kbps"] * 1000
        if (dump / f"{s}.csv").exists():
            t = time.process_time()
            s1.ticks_for(run, s, dump, no_truth, rate, T)          # in memory only, nothing written
            cpu_tick += time.process_time() - t
        t = time.process_time()
        df = s3.load_flow(f)
        r = s3.run_cusum(df, label, fit["g_ref"]["v2"], False)
        s5.on_spans(r, s3.THETA_ON)
        cpu_det += time.process_time() - t
        dur += len(df) * T
        flows += 1
    per_cs = (cpu_tick + cpu_det) / dur       # CPU seconds per client-second
    L = ["# Total cost in FlowBot's terms (user 2026-11-23 item 5)\n", __doc__.split("Item 5:")[1].strip() + "\n",
         f"Detector measured on {rd.name}: {flows} flows, {dur:.0f} client-s; tick building {cpu_tick:.1f} CPU-s, "
         f"CUSUM + alarm {cpu_det:.1f} CPU-s -> {per_cs * 1000:.3f} ms CPU per client-second "
         f"(tick building {cpu_tick / dur * 1000:.3f}, CUSUM {cpu_det / dur * 1000:.3f}).\n",
         "| clients | run | events | detector cores | marks (D3) cores | hard reader (c2-D3) cores | total cores | per client (milli-cores) |",
         "|---|---|---|---|---|---|---|---|"]
    import vote_eval as VE
    rows = {json.loads(x)["run"]: json.loads(x) for x in (OUT / "sim-rows.jsonl").read_text().splitlines() if x.strip()} \
        if (OUT / "sim-rows.jsonl").exists() else {}
    picks = [("quic-C1", "sim-C-C1-uneven-n100-pfifo-r1"), ("quic-C2", "sim-C-C2-L10-n300-pfifo-r1"),
             ("quic-C3", "sim-C-C3-uneven-n1000-pfifo-r1.a2")]
    for grp, name in picks:
        rdir = ROOT / "simulation" / "runs" / "stageC-quic" / grp / name
        ctx, load = VE.sim_ctx(rdir)
        import sim_groups as SG
        clients, events, leaves = SG.setup(rdir)
        wall = float(load[2].shape[1] * load[1])
        t = time.process_time()
        for e in events:
            VE.sim_raw(ctx, e, clients, "D3", None)
        cm = time.process_time() - t
        rr = rows.get(name)
        cr = None
        if rr:
            x = next((x for x in rr["rows"] if x["reader"] == "hard" and x["ver"] == "c2-D3"), None)
            cr = sum(x["cost_ms"]) / 1000 if x else None
        det = per_cs * len(clients) * wall
        tot = det + cm + (cr or 0)
        L.append(f"| {len(clients)} | {name} | {len(events)} | {det / wall:.3f} | {cm / wall:.4f} | "
                 f"{'-' if cr is None else f'{cr / wall:.5f}'} | {tot / wall:.3f} | {1000 * tot / wall / len(clients):.2f} |")
    L.append("\nWall time = the run's simulated duration (ticks x T). The event matrix itself (alarm starts to events) "
             "is not timed separately (FLAG: a count per tick, small next to the detector).\n")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "cost.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    {"diag": diag, "cost": cost}[sys.argv[1]]()

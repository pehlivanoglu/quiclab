#!/usr/bin/env python3
"""D5 tables. Reads scratchpad d5/ctrl-rows.jsonl, rows-tick33.jsonl, join-rows.jsonl, D5/tick33-rows.jsonl and the
D4 v3 rows (scratchpad d4/rows3-tick.jsonl, D4/tick-rows.jsonl). Writes D5/tables.md.

    d5report.py ctrl | tick | join
"""
from __future__ import annotations

import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "D4")]
import d4report3 as R3  # noqa: E402

SCR = Path("/tmp/claude-1001/-home-ubuntu-Research-Repos-multirelay/17702663-b377-4c54-8472-38043146a953/scratchpad")
jl = R3.jl


def pc(v, q):
    v = [x for x in v if x is not None and not (isinstance(x, float) and math.isnan(x))]
    return float(np.percentile(v, q)) if v else math.nan


def f(x, d=3):
    return "-" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.{d}f}"


def share(v):
    v = list(v)
    return sum(v) / len(v) if v else math.nan


def ctrl():
    R = [r for r in jl(SCR / "d5" / "ctrl-rows.jsonl")]
    bad = [r["run"] for r in R if "error" in r]
    R = [r for r in R if "error" not in r]
    L = [f"Runs {len(R)} (errors {len(bad)}). Spans equal to B v3-x1 on "
         f"{sum(f_['spans_equal'] for r in R for f_ in r['flows'].values())} / {sum(len(r['flows']) for r in R)} flows.", ""]
    C = [(r, fo) for r in R for s, fo in r["flows"].items() if s == "sub-ctrl"]
    Vd = [(r, fo) for r in R for s, fo in r["flows"].items() if s != "sub-ctrl"]
    # b) rates
    def rate(rows):
        n = sum(fo["n_starts"] for _, fo in rows)
        h = sum(fo["flow_h"] for _, fo in rows)
        du = [x for _, fo in rows for x in fo["dur"]]
        fa = sum(1 for _, fo in rows for x in fo["starts"] if x.get("cls", "FA_C") == "FA_C")
        cl = sum(fo.get("clear_s", 0) for _, fo in rows) / 3600
        return n, h, n / h if h else math.nan, pc(du, 50), pc(du, 90), fa, cl
    L += ["### 1b. Alarms: control client against the video clients of the same runs", "",
          "| flows | flows (n) | alarm starts | flow-hours | starts per flow-hour | duration p50 / p90 s | false starts in CLEAR cells (FA_C) | CLEAR flow-hours | FA_C per CLEAR flow-hour |",
          "|---|---|---|---|---|---|---|---|---|"]
    for name, rows in (("sub-ctrl", C), ("video", Vd)):
        n, h, rt, d50, d90, fa, cl = rate(rows)
        L.append(f"| {name} | {len(rows)} | {n} | {h:.1f} | {rt:.2f} | {f(d50, 2)} / {f(d90, 2)} | {fa} | {cl:.1f} | {fa / cl:.2f} |")
    L.append("")
    L.append("sub-ctrl has no GT-L episode in any run, so every one of its starts is a false start in the cell it falls in (FA_C when the cell is CLEAR).")
    L.append("")
    per = sorted(((fo["n_starts"], r["run"]) for r, fo in C), reverse=True)
    tot = sum(n for n, _ in per)
    with_any = sum(1 for n, _ in per if n)
    L += [f"Spread over runs: {with_any} of {len(per)} runs have at least one sub-ctrl alarm; "
          f"the top 10 runs hold {sum(n for n, _ in per[:10])} of {tot} starts ({sum(n for n, _ in per[:10]) / tot:.2f}); top 25: {sum(n for n, _ in per[:25]) / tot:.2f}. "
          f"Top runs: " + ", ".join(f"{run} {n}" for n, run in per[:10]) + ".", ""]
    for key, lab in (("type", "run family (type)"), ("aqm", "queue type"), ("topology", "topology")):
        g = defaultdict(lambda: [0, 0.0, 0, 0, 0.0])
        for r, fo in C:
            x = g[r.get(key)]
            x[0] += fo["n_starts"]
            x[1] += fo["flow_h"]
            x[2] += 1
            x[3] += fo["n_starts"] > 0
        for r, fo in Vd:
            g[r.get(key)][4] += fo["n_starts"] / max(fo["flow_h"], 1e-9) * 0 + fo["n_starts"]
        vh = defaultdict(float)
        for r, fo in Vd:
            vh[r.get(key)] += fo["flow_h"]
        L += [f"By {lab}:", "", f"| {lab} | runs | runs with a sub-ctrl alarm | sub-ctrl starts | sub-ctrl starts / flow-h | video starts / flow-h |", "|---|---|---|---|---|---|"]
        for k, x in sorted(g.items(), key=lambda kv: -kv[1][0]):
            L.append(f"| {k} | {x[2]} | {x[3]} | {x[0]} | {x[0] / x[1]:.2f} | {x[4] / vh[k]:.1f} |")
        L.append("")
    # c1 sparse input
    def tick_stats(rows):
        T = sum(fo["ticks"] for _, fo in rows)
        return (share(fo["acks_per_tick"] for _, fo in rows), share(fo["sent_per_tick"] for _, fo in rows),
                sum(fo["empty"] for _, fo in rows) / T, sum(fo["carried"] for _, fo in rows) / T, sum(fo["no_data"] for _, fo in rows) / T)
    V25 = [(r, fo) for r in R for s, fo in r["flows"].items() if s != "sub-ctrl" and abs(fo["sent_per_tick"] - C[0][1]["sent_per_tick"]) < 3]
    L += ["### 1c.1 Sparse input (ticks after the warm-up)", "",
          "| flows | ACKs per tick (mean of flows) | packets sent per tick | empty ticks | carried ticks | no-data ticks |", "|---|---|---|---|---|---|"]
    for name, rows in (("sub-ctrl", C), ("video, all", Vd), ("video, same sent packets per tick as sub-ctrl (+-3)", V25)):
        a, b, e, c, n = tick_stats(rows)
        L.append(f"| {name} ({len(rows)}) | {a:.2f} | {b:.2f} | {e:.3f} | {c:.3f} | {n:.3f} |")
    L.append("")
    # c2 shared path, c3 coupling, c4 quiet path, c5 own link
    cs = [x for _, fo in C for x in fo["starts"]]
    vs = [x for _, fo in Vd for x in fo["starts"] if x.get("cls") == "FA_C"]
    vtp = [x for _, fo in Vd for x in fo["starts"] if x.get("cls") == "TP"]
    nv = sum(x.get("near_video", False) for x in cs)
    ch_hit = sum(fo.get("near_video_chance", [0, 0])[0] for _, fo in C)
    ch_tot = sum(fo.get("near_video_chance", [0, 0])[1] for _, fo in C)
    L += ["### 1c.2-3 Shared path and coupling (sub-ctrl alarm starts)", "",
          f"- starts {len(cs)}; inside a GT1 episode on a hop of its path: {sum(x['gt1'] for x in cs)} ({share(x['gt1'] for x in cs):.3f}); "
          f"inside a stimulus window of a hop it crosses: {sum(x['stim'] for x in cs)} ({share(x['stim'] for x in cs):.3f}).",
          f"- within 1 s of a video client's alarm start of the same run: {nv} ({nv / len(cs):.3f}); chance (100 shifted copies): {ch_hit / ch_tot:.3f} ({ch_hit} / {ch_tot}).",
          f"- x1 of sub-ctrl during GT1 episodes on the other clients' links vs outside them (mean of flows, ms): "
          f"{share(fo['x1_in_other_gt1'] for _, fo in C if fo['x1_in_other_gt1'] is not None):.3f} vs {share(fo['x1_out_other_gt1'] for _, fo in C if fo['x1_out_other_gt1'] is not None):.3f}.", ""]

    def row4(name, xs):
        return (f"| {name} | {len(xs)} | {f(pc([x['x1'] for x in xs], 50), 2)} / {f(pc([x['x1'] for x in xs], 90), 2)} | "
                f"{f(pc([x['mu1'] for x in xs], 50), 2)} | {f(pc([x['sd1'] for x in xs], 50), 3)} / {f(pc([x['sd2'] for x in xs], 50), 3)} | "
                f"{share(x['fl1'] for x in xs):.3f} / {share(x['fl2'] for x in xs):.3f} | {f(pc([x['z1'] for x in xs], 50), 2)} / {f(pc([x['z2'] for x in xs], 50), 2)} | "
                f"{f(pc([x['loss'] for x in xs], 50), 2)} ({share(x['loss'] > 0 for x in xs):.3f}) | "
                f"{f(pc([x.get('q_ms') for x in xs], 50), 2)} / {f(pc([x.get('q_ms') for x in xs], 90), 2)} | "
                f"{share((x.get('since_kf') is not None and x['since_kf'] < 0.2) for x in xs):.3f} |")
    L += ["### 1c.4-5 At the alarm start", "",
          "| starts | n | x1 ms p50 / p90 | running mean F1 ms p50 | sigma F1 / F2 ms p50 | sigma at floor F1 / F2 | z1 / z2 p50 | loss term p50 (share > 0) | own egress queue ms p50 / p90 | within 0.2 s after a keyframe |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    L += [row4("sub-ctrl (all false)", cs), row4("video, false (FA_C)", vs), row4("video, true (TP)", vtp), ""]
    L += [f"Over the run (armed, unmasked ticks): sigma F1 at floor sub-ctrl {sum(fo['floor1'] for _, fo in C) / sum(fo['live'] for _, fo in C):.3f}, "
          f"video {sum(fo['floor1'] for _, fo in Vd) / sum(fo['live'] for _, fo in Vd):.4f}; sigma F2 at floor sub-ctrl "
          f"{sum(fo['floor2'] for _, fo in C) / sum(fo['live'] for _, fo in C):.3f}, video {sum(fo['floor2'] for _, fo in Vd) / sum(fo['live'] for _, fo in Vd):.4f}. "
          f"sigma F1 p50 of flows: sub-ctrl {pc([fo['sd1_p50'] for _, fo in C], 50):.3f} ms, video {pc([fo['sd1_p50'] for _, fo in Vd], 50):.3f} ms; "
          f"x1 p50 of flows: sub-ctrl {pc([fo['x1_p50'] for _, fo in C], 50):.3f} ms, video {pc([fo['x1_p50'] for _, fo in Vd], 50):.3f} ms. "
          f"Uniform expectation for 'within 0.2 s after a keyframe' at GOP 1 s: 0.20.", ""]
    # quiet video flows: video flows whose sigma F1 p50 is small
    qv = [(r, fo) for r, fo in Vd if fo["sd1_p50"] is not None and fo["sd1_p50"] < 1.0]
    L += [f"Video flows with sigma F1 p50 < 1 ms: {len(qv)} of {len(Vd)}; their FA_C starts {sum(1 for _, fo in qv for x in fo['starts'] if x.get('cls') == 'FA_C')} "
          f"over {sum(fo.get('clear_s', 0) for _, fo in qv) / 3600:.1f} CLEAR flow-hours.", ""]
    # small-x1 sub-ctrl alarms
    small = [x for x in cs if x["x1"] is not None and x["x1"] < 5]
    L += [f"sub-ctrl starts with x1 < 5 ms: {len(small)} of {len(cs)}; of these with sigma F1 at the floor: {sum(x['fl1'] for x in small)}.", ""]
    # candidate for the worked example: a sub-ctrl start in a run with few starts, near the median x1
    med = pc([x["x1"] for x in cs], 50)
    best = min(((abs((x["x1"] or 0) - med), r["run"], x["t"]) for r, fo in C for x in fo["starts"] if r["aqm"] == "pfifo"), default=None)
    L += [f"Example candidate (sub-ctrl start with x1 nearest the median, pfifo): {best}", ""]
    (HERE / "tables-ctrl.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


def tick():
    T5 = {r["run"]: r for r in jl(HERE / "tick33-rows.jsonl") if "error" not in r}
    T4 = {r["run"]: r for r in jl(P1 / "D4" / "tick-rows.jsonl") if "error" not in r}
    S5 = {r["run"]: r for r in jl(SCR / "d5" / "rows-tick33.jsonl") if "error" not in r}
    S4 = {r["run"]: r for r in jl(SCR / "d4" / "rows3-tick.jsonl") if "error" not in r}
    grp = lambda run: "15" if "fps15" in run else "60" if "fps60" in run else "30"  # noqa: E731
    sets = [("frame", "frame interval", S4, T4, (("v3-n5", "n5"), ("v3-n6", "n6"))),
            ("t25", "25 ms", S4, T4, (("t25-n5", "n5"), ("t25-n6", "n6"))), ("t33", "33 ms", S5, T5, (("t33-n5", "n5"), ("t33-n6", "n6"))),
            ("t50", "50 ms", S4, T4, (("t50-n5", "n5"), ("t50-n6", "n6"))), ("t33e", "33 ms, empty adds nothing", S5, T5, (("t33e-n5", "n5"), ("t33e-n6", "n6")))]
    H = ["runs", "n intervals = ms", "P rule C", "P rule O", "GT1 P", "onset R", "alarm-on R", "delay p50 / p90 ms", "FA rule C", "FA rule O",
         "on at harm (GT-L)", "alarms", "empty ticks", "carried ticks", "no-data ticks"]
    L = ["| fps | interval | level | " + " | ".join(H) + " |", "|---|---|---|" + "---|" * len(H)]
    res = {}
    sib = {"v4-A2-sburst-def-pfifo-r1", "v4-A2-sburst-def-codel-r1"}
    for g in ("15", "30", "60"):
        for tk, name, SS, TT, ds in sets:
            rs = [r for run, r in SS.items() if grp(run) == g and (g != "30" or tk in ("frame", "t25", "t50") or run in sib)]
            if g == "30" and tk in ("t33", "t33e"):
                continue
            if not rs:
                continue
            tt = [v for r in rs for v in (TT[r["run"]]["ticks"] if tk in ("t33", "t33e") else TT[r["run"]]["ticks"][tk]).values()]
            n_ = sum(v["n"] for v in tt)
            Tms = sorted({round(1000 * v["T"]) for v in tt})
            for det, lv in ds:
                y = R3.m(R3.agg(rs, det))
                res[(g, tk, lv)] = y
                ni = {"n5": 5, "n6": 6}[lv]
                car = sum(v.get("carried", 0) for v in tt) / n_ if "carried" in tt[0] else math.nan
                L.append(f"| {g} (few runs: {y['runs']}) | {name} | {lv} | {y['runs']} | {'/'.join(f'{ni * t:.0f}' for t in Tms)} | {f(y['P_C'])} | {f(y['P_O'])} | {f(y['P_G1'])} | "
                         f"{f(y['R'])} | {f(y['AON'])} | {R3.ms(y['D50'])} / {R3.ms(y['D90'])} | {f(y['FA_C'], 2)} | {f(y['FA_O'], 2)} | {f(y['H_L'])} | {y['n_al']:.0f} | "
                         f"{sum(v['empty'] for v in tt) / n_:.3f} | {f(car)} | {sum(v['no_data'] for v in tt) / n_:.3f} |")
    rat = lambda u, v: f"{u / v:.2f}" if v and not math.isnan(u) and not math.isnan(v) and v > 0 else "-"  # noqa: E731
    L += ["", "Ratio to the 30 fps value (15 / 30, 60 / 30); at 33 ms the 30 fps value is the frame-interval value (identical spans):", "",
          "| interval | level | delay p50 | delay p90 | FA rule C | FA rule O |", "|---|---|---|---|---|---|"]
    for tk, name, *_r, ds in sets:
        for _d, lv in ds:
            c30 = res.get(("30", tk if tk not in ("t33", "t33e") else "frame", lv))
            c = [res.get(("15", tk, lv)), c30, res.get(("60", tk, lv))]
            if None in c:
                continue
            L.append(f"| {name} | {lv} | " + " | ".join(f"{rat(c[0][k], c[1][k])}, {rat(c[2][k], c[1][k])}" for k in ("D50", "D90", "FA_C", "FA_O")) + " |")
    # carried share of g at 15 fps
    L += ["", "Share of g at the alarm built on carried ticks (t33, sum of positive increments in the excursion before each alarm):", "",
          "| fps | level | alarms | carried ticks (share of ticks) | g increments on carried ticks / all increments (pooled) | alarms with > 25 % of g from carried ticks |", "|---|---|---|---|---|---|"]
    for g in ("15", "60"):
        rs = [r for run, r in T5.items() if grp(run) == g]
        tt = [v for r in rs for v in r["ticks"].values()]
        for lv in ("n5", "n6"):
            al = [x for r in rs for v in r["carried_g"][lv].values() for x in v]
            tot = sum(a for a, b in al)
            car = sum(b for a, b in al)
            L.append(f"| {g} | {lv} | {len(al)} | {sum(v['carried'] for v in tt)} ({sum(v['carried'] for v in tt) / sum(v['n'] for v in tt):.3f}) | "
                     f"{car / tot:.3f} | {sum(1 for a, b in al if a and b / a > 0.25)} |")
    (HERE / "tables-tick.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


def join():
    R = [r for r in jl(SCR / "d5" / "join-rows.jsonl") if "error" not in r]
    L = [f"Runs {len(R)}: " + ", ".join(f"{t} {n}" for t, n in Counter(r['type'] for r in R).items()) + ".", ""]
    fl = [(r, s, fo) for r in R for s, fo in r["flows"].items()]
    vid = [(r, s, fo) for r, s, fo in fl if s != "sub-ctrl"]
    L.append(f"Share of time with the alarm on (after warm-up), video flows: p50 {pc([fo['on_share'] for _, _, fo in vid], 50):.3f}, "
             f"mean {share(fo['on_share'] for _, _, fo in vid):.3f}; sub-ctrl {share(fo['on_share'] for r, s, fo in fl if s == 'sub-ctrl'):.3f}.")
    J = [(r, s, j) for r, s, fo in vid for j in fo["joins"]]
    L.append(f"Joins x flows on the joined hop: {len(J)}; GT1 on the hop already at the join start: {share(j['g1_at_start'] for _, _, j in J):.3f}; "
             f"a GT-L episode of the flow active at the join start: {share(j['gtl_at_start'] for _, _, j in J):.3f}; alarm already on: {share(j['on_at_start'] for _, _, j in J):.3f}.")
    L.append("")
    edges = [(-5, 0), (0, 5), (5, 10), (10, 15), (15, 30), (30, 40), (40, 60)]
    L += ["Alarm starts on flows crossing the joined hop, by time since the join start (ramp 0-15 s, plateau 15-30 s, ramp down 30-40 s, then after):", "",
          "| time since join s | starts | TP | FA_C | AMB | NODATA | other |", "|---|---|---|---|---|---|---|"]
    for a, b in edges:
        st = [c for _, _, j in J for t, c in j["starts"] if a <= t < b]
        cc = Counter(st)
        L.append(f"| {a} .. {b} | {len(st)} | {cc['TP']} | {cc['FA_C']} | {cc['AMB']} | {cc['NODATA']} | {cc['other']} |")
    L.append("")
    L += ["Per 1 s bin since the join start (medians over joins x flows): x1, running mean and sigma of F1, alarm on, in GT-L episode, GT1 on the hop, hop queue ms:", "",
          "| s | x1 ms | mean F1 ms | sigma F1 ms | alarm on | in GT-L | GT1 | queue ms |", "|---|---|---|---|---|---|---|---|"]
    by = defaultdict(list)
    for _, _, j in J:
        for row in j["bins"]:
            by[row[0]].append(row)
    for k in sorted(by):
        if k in (-5, -2, 0, 1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 35, 40, 45, 50, 55):
            v = by[k]
            L.append(f"| {k} | {f(pc([x[1] for x in v], 50), 1)} | {f(pc([x[2] for x in v], 50), 1)} | {f(pc([x[3] for x in v], 50), 2)} | {share(x[4] for x in v):.2f} | "
                     f"{share(x[5] for x in v):.2f} | {share(x[6] for x in v):.2f} | {f(pc([x[7] for x in v], 50), 1)} |")
    L.append("")
    # all starts per flow by class over the whole run window (outside joins)
    (HERE / "tables-join.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    {"ctrl": ctrl, "tick": tick, "join": join}[sys.argv[1]]()

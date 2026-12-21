#!/usr/bin/env python3
"""QUESTION 'load, hytb, need_path, join runs'. Nothing frozen changes; outputs only under --out (outside quiclab and /tmp).

    rq3.py replay --out DIR [--jobs N]   frozen detector replayed in memory (rnums.sigmod copy, only an appended
                                         recording line) on the matched U / s cells, the hytb runs and the join runs
                                         -> DIR/rq3-replay.jsonl
    rq3.py report --out DIR              items 1, 2, 4, 6 from DIR/f6/rows.jsonl (+ DIR/rq3-replay.jsonl when present)
                                         -> DIR/rq3.md

Matched sets (FLAG, defined here): cells of the main list with equal S1 columns type, topology, queues, cc, fps, gop_ms,
ip_ratio, bitrates_kbps, client_buffer_ms, sender_queue_ms, adaptation, jitter, random_loss, reverse_path, access_delay_ms,
stim_kinds, stim_u, stim_d_s, stim_windows, keyframe_phases_ms, churn, background kind and the other one of (s, U), and
queue_limits equal or different in exactly one entry (packet limits of time-sized queues follow the bottleneck capacity,
which changes with U and s); at least two values of the varied parameter. Campaign generation (v3 / v4) is reported per
cell, not required equal.
Replay, per flow: sigma = sqrt(var_F1) on calm armed ticks (as rnums sigma); z1 = s_F1 / delta + delta / 2 on valid ticks
(armed, not masked, not no-data, F1 finite); g = the CUSUM value, level = theta_on x 2 G = 36. Per corrected GT-L episode
(a >= warm-up): onset hit (a start in [a - 1 s, min(b, a + 2 s)]), max z1 and max g / 36 in that window and in [a, b].
Per alarm start (>= warm-up): z1 at the start tick, inside an episode window [a - 1 s, b] or not, inside a GT1 window
(d4score3: [a - Tf, b + R_h + Tf] over the GT1 episodes of the flow's hops) or not.
"""
from __future__ import annotations

import csv
import json
import math
import re
import shutil
import sys
import tempfile
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path.insert(0, str(HERE))
import rnums as N  # noqa: E402  (paths, sigmod)

FP = N.FP
OUT = None
KEYS = ["type", "topology", "queues", "cc", "fps", "gop_ms", "ip_ratio", "bitrates_kbps", "client_buffer_ms", "sender_queue_ms",
        "adaptation", "jitter", "random_loss", "reverse_path", "access_delay_ms", "stim_kinds", "stim_u", "stim_d_s", "stim_windows",
        "keyframe_phases_ms", "churn"]


def cellinfo():
    return {c["cell"]: c for c in csv.DictReader(open(P1 / "S1" / "s1-cells.csv"))}


def bg(c):
    m = re.search(r"^(\S*) \(s ([0-9.]*), U ([0-9.]*), point ([^)]*)\)", c["background"])
    return m.groups() if m else (None, None, None, None)


def matched_sets(cells, varied):
    """[[(value, cell), ...]] for varied in ('U', 's')."""
    C = cellinfo()
    idx = 2 if varied == "U" else 1
    g = defaultdict(list)
    for c in cells:
        b = bg(C[c])
        if not b[idx]:
            continue
        other = b[1] if idx == 2 else b[2]
        g[tuple(C[c][k] for k in KEYS) + (b[0], other)].append((b[idx], c))
    out = []
    for v in g.values():
        lim = {c: sorted(C[c]["queue_limits"].split()) for _, c in v}
        rest = list(v)
        while rest:                                   # cluster by queue limits differing in at most one entry
            seed = rest.pop(0)
            grp = [seed]
            for x in list(rest):
                if all(len(set(lim[x[1]]) ^ set(lim[y[1]])) <= 2 and len(lim[x[1]]) == len(lim[y[1]]) for y in grp):
                    grp.append(x)
                    rest.remove(x)
            if len({u for u, _ in grp}) > 1:
                out.append(sorted(grp, key=lambda t: (float(t[0]), t[1])))
    return sorted(out, key=lambda s: s[0][1])


def targets():
    import f6report as R
    items = N.main_items()
    cells = sorted({R.cell(h["run"]) for h in items})
    want = {c for v in ("U", "s") for s in matched_sets(cells, v) for _, c in s}
    out = []
    for h in items:
        c = R.cell(h["run"])
        tag = []
        if c in want:
            tag.append("matched")
        if "-hytb-" in h["run"]:
            tag.append("hytb")
        if "-sjoin-" in h["run"] or "-hjoin-" in h["run"]:
            tag.append("join")
        if tag:
            out.append({**h, "tags": tag})
    return out


def stepb_row(h):
    import b3
    for x in open(b3.STEPB):
        if x.startswith('{"run": "' + h["run"] + '"') and f'"campaign": "{h["campaign"]}"' in x[:300]:
            return json.loads(x)
    raise KeyError(h["run"])


def _rep(h):
    import csv as _csv
    import det_eval as d
    import gt1 as GT1
    import k5_contrib as K
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    import shadow_v3 as V
    import stepb_report as S
    import gtl_fix as FX
    from runpath import resolve
    try:
        rd = resolve(str(FP.Q / ".runs" / h["campaign"] / h["run"]))
        before = K.folder_state(rd)
        B = FP.B
        B.b3.TMP_ROOT = OUT / "ticks"
        B.b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=B.b3.TMP_ROOT))
        try:
            B.b3.patch_ticks(tmp)
            run = d.Run(rd)
            fl, how = FP.tick_frames(run, tmp)
            G1, hops, R_h = defaultdict(list), defaultdict(set), {}
            if "join" in h["tags"]:
                plan = json.loads((rd / "v3-plan.json").read_text())
                rtt = GT1.base_rtts(run)
                for e in plan["egress"].values():
                    R_h[e["hop"]] = max((rtt.get(c, 0.0) for c in e["clients"]), default=0.0)
                    for c in e["clients"]:
                        hops[c].add(e["hop"])
                g1f = rd / "truth" / "gt1.csv"
                if g1f.exists():
                    for x in _csv.DictReader(open(g1f)):
                        G1[x["hop"]].append((float(x["start_s"]), float(x["end_s"])))
            Tf = 1.0 / run.topology["publishers"][run.pub].get("fps", 30)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        if K.folder_state(rd) != before:
            raise RuntimeError("run folder changed")
        r = stepb_row(h)
        S.prep(r)
        ref = SPK.get((h["campaign"], h["run"]), {})
        m = N.sigmod()
        G = FP.G
        lvl = s3.THETA_ON * 2 * G
        out = {"campaign": h["campaign"], "run": h["run"], "tags": h["tags"], "ticks": how, "flows": {}}
        for s, df in fl.items():
            f = r["flows"].get(s)
            if f is None:
                continue
            FX.fix_flow(f, S)
            m.SIGLOG.clear()
            res = m.run_cusum(df, V.LABEL, G, False)
            sig = np.array(m.SIGLOG)
            on = s5.on_spans(res, m.THETA_ON)
            t, Gs, sf = res["t"], res["G"], res["s_f"]
            same = [round(a, 3) for a, _b, _o in on] == [round(v[0], 3) for v in ref.get(s, [])]
            valid = ~df.masked.to_numpy(bool) & ~df.no_data.to_numpy(bool) & np.isfinite(df["F1"].to_numpy(float))
            if res["armed"] is not None:
                valid[:res["armed"]] = False
            z1 = np.where(valid, sf["F1"] / s3.DELTA + s3.DELTA / 2, np.nan)
            E = [(a, b) for a, b in f["gtl"] if a >= S.WARM]
            st = sorted(a for a, _b, _o in on if a >= S.WARM)
            sp = [(a, b) for a, b, _o in on]

            def mx(arr, lo, hi):
                i0, i1 = np.searchsorted(t, lo), np.searchsorted(t, hi, side="right")
                w = arr[i0:i1]
                return round(float(np.nanmax(w)), 3) if len(w) and np.isfinite(w).any() else None
            eps = []
            if "hytb" in h["tags"]:
                for a, b in E:
                    lo, hi = a - S.PRE, min(b, a + S.POST)
                    hit = any(lo <= x <= hi for x in st)
                    eps.append({"a": a, "b": b, "hit": hit, "on_win": any(x <= hi and y >= lo for x, y in sp),
                                "z1_win": mx(z1, lo, hi), "g_win": mx(Gs / lvl, lo, hi), "z1_ep": mx(z1, a, b), "g_ep": mx(Gs / lvl, a, b)})
            starts = []
            if "join" in h["tags"]:
                g1w = [(a - Tf, b + R_h.get(hp, 0.0) + Tf) for hp in hops.get(s, ()) for a, b in G1.get(hp, [])]
                for x in st:
                    k = min(int(np.searchsorted(t, x)), len(t) - 1)
                    starts.append({"t": x, "z1": None if not np.isfinite(z1[k]) else round(float(z1[k]), 3),
                                   "z1_max_1s": mx(z1, x - 1, x), "in_ep": any(a - S.PRE <= x <= b for a, b in E),
                                   "in_g1": any(p <= x <= q for p, q in g1w)})
            out["flows"][s] = {"ctrl": s == "sub-ctrl", "same_as_frozen": same, "sig_p50": float(np.median(sig)) if len(sig) else None,
                               "eps": eps, "starts": starts}
        return out
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"campaign": h["campaign"], "run": h["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


SPK = {}


def _init():
    for x in open(P1 / "F6" / "rows.jsonl"):
        if x.strip() and '"error"' not in x[:300]:
            r = json.loads(x)
            SPK[(r["campaign"], r["run"])] = r["spans"]["n6"]


def replay(jobs):
    items = targets()
    print(len(items), "runs", flush=True)
    with Pool(jobs, initializer=_init, maxtasksperchild=10) as p, (OUT / "rq3-replay.jsonl").open("w") as fh:
        for k, r in enumerate(p.imap_unordered(_rep, items), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(k, r["run"], r.get("ticks", ""), r.get("error", ""), r.get("tb", "")[-600:], flush=True)


def report():
    import f6report as R
    import b3
    C = cellinfo()
    rows = [r for r in R.jl(OUT / "f6" / "rows.jsonl") if "error" not in r]
    stepb = set()
    for x in open(b3.STEPB):
        if x.strip() and '"error"' not in x[:300]:
            h = json.loads(x[:x.index(', "duration"')] + "}")
            stepb.add((h["campaign"], h["run"]))
    rm = FP.removed()
    mainr = [r for r in rows if (r["campaign"], r["run"]) in stepb and r["run"] not in rm]
    byc = defaultdict(list)
    for r in mainr:
        byc[R.cell(r["run"])].append(r)
    RP = {}
    rp = OUT / "rq3-replay.jsonl"
    if rp.exists():
        for x in open(rp):
            q = json.loads(x)
            if "error" not in q:
                RP[q["run"]] = q
    f3, f2, ms = R.f3, R.f2, R.ms
    NOC = R.NOC[1]

    def sig(rs):
        v = [f["sig_p50"] for r in rs for s, f in RP.get(r["run"], {}).get("flows", {}).items() if s != "sub-ctrl" and f["sig_p50"] is not None]
        return (f"{np.median(v):.2f}" if v else "-"), len(v)

    def line(name, rs, extra=""):
        y = R.m(R.agg(rs, "f6:n6", NOC))
        sg, nsg = sig(rs)
        return (f"| {name}{R.few(y['runs'])} | {y['runs']} | {f3(y['P_C'])} | {f3(y['R'])} | {f3(y['AON'])} | {ms(y['D50'])} / {ms(y['D90'])} | "
                f"{f2(y['FA_C'])} / {f2(y['FA_O'])} | {sg} ({nsg}) |{extra}")
    H = "| {} | runs | P rule C | onset R | alarm-on R | delay p50 / p90 ms | FA rule C / O | sigma F1 p50 ms (video flows) |"
    L = ["# rq3: matched U / s sets, hytb, join (rows rebuilt in " + str(OUT) + ")", "",
         f"Replay: {len(RP)} runs" + (f", starts equal to F6 n6 on {sum(f['same_as_frozen'] for q in RP.values() for f in q['flows'].values())} of "
                                      f"{sum(len(q['flows']) for q in RP.values())} flows" if RP else " (not run yet: sigma columns '-')"), ""]
    for v in ("U", "s"):
        sets = matched_sets(sorted(byc), v)
        L += [f"## Matched sets by {v} ({len(sets)} sets; without sub-ctrl)", "", "Per set:", "",
              H.format("set / " + v + " / cell (generation)"), "|---|---|---|---|---|---|---|---|"]
        pooled = defaultdict(list)
        for i, sset in enumerate(sets, 1):
            for val, c in sset:
                pooled[val] += byc[c]
                L.append(line(f"{i}. {v} {val}: {c} ({C[c]['campaign']})", byc[c]))
        L += ["", f"Pooled over the matched sets, by {v}:", "", H.format(v), "|---|---|---|---|---|---|---|---|"]
        for val in sorted(pooled, key=float):
            L.append(line(val, pooled[val]))
        L.append("")
        # within-set direction of the delay p50
        up = down = 0
        for sset in sets:
            vals = sorted({u for u, _ in sset}, key=float)
            d = [R.m(R.agg([r for u, c in sset if u == val for r in byc[c]], "f6:n6", NOC))["D50"] for val in vals]
            if all(np.isfinite(d)):
                up += d[-1] > d[0]
                down += d[-1] < d[0]
        L += [f"Delay p50 at the highest vs the lowest {v} inside a set: higher in {up} sets, lower in {down} sets (of {len(sets)}).", ""]
    # hytb
    hy = [r for r in mainr if "-hytb-" in r["run"]]
    L += ["## hytb (main list)", "", "### a. Per variant", "", "| variant | runs | episodes | onset R | alarm-on R | delay p50 / p90 ms | harmful share (GT-H 600) |",
          "|---|---|---|---|---|---|---|"]
    var = defaultdict(list)
    for r in hy:
        var[R.cell(r["run"]).split("-hytb-")[1].rsplit("-", 1)[0]].append(r)
    for vn in sorted(var):
        rs = var[vn]
        a = R.agg(rs, "f6:n6", NOC)
        y = R.m(a)
        ep = sum(f["ep_new"] for r in rs for f in r["flows"].values() if not f["sub_ctrl"])
        hl = sum(f["hl_n"] for r in rs for f in r["flows"].values() if not f["sub_ctrl"])
        L.append(f"| {vn} | {len(rs)} | {int(a['ep'])} | {f3(y['R'])} | {f3(y['AON'])} | {ms(y['D50'])} / {ms(y['D90'])} | {hl / ep:.3f} ({hl} / {ep}) |")
    ep = sum(f["ep_new"] for r in hy for f in r["flows"].values() if not f["sub_ctrl"])
    hl = sum(f["hl_n"] for r in hy for f in r["flows"].values() if not f["sub_ctrl"])
    L += ["", f"d. Harmful share over all hytb runs: {hl / ep:.3f} ({hl} / {ep}).", "", "### b. Per client: alarm-on R (episodes)", ""]
    for r in sorted(hy, key=lambda r: r["run"]):
        L.append(f"- {r['run']}: " + ", ".join(f"{s} {f['det']['f6:n6']['aon'] / f['det']['f6:n6']['ep']:.2f} ({int(f['det']['f6:n6']['ep'])})"
                                                for s, f in sorted(r["flows"].items()) if not f["sub_ctrl"] and f["det"]["f6:n6"]["ep"]))
    L.append("")
    L += ["### c. Episodes with no alarm start in the onset window (replay)", ""]
    miss = [(q["run"], s, e) for q in RP.values() if "hytb" in q["tags"] for s, f in q["flows"].items() if s != "sub-ctrl" for e in f["eps"] if not e["hit"]]
    if miss:
        g = lambda k, sel: [e[k] for _r, _s, e in miss if sel(e) and e[k] is not None]  # noqa: E731
        for name, sel in (("all missed", lambda e: True), ("missed, alarm on in the window (held from before)", lambda e: e["on_win"]),
                          ("missed, alarm off in the whole window", lambda e: not e["on_win"])):
            n = sum(1 for _r, _s, e in miss if sel(e))
            gw, ge = g("g_win", sel), g("g_ep", sel)
            L.append(f"- {name}: {n} episodes; max z1 in the window p50 {np.median(g('z1_win', sel)) if g('z1_win', sel) else float('nan'):.2f}; "
                     f"max g / level in the window p50 {np.median(gw) if gw else float('nan'):.2f} (p90 {np.percentile(gw, 90) if gw else float('nan'):.2f}); "
                     f"over [a, b]: max z1 p50 {np.median(g('z1_ep', sel)) if g('z1_ep', sel) else float('nan'):.2f}, max g / level p50 "
                     f"{np.median(ge) if ge else float('nan'):.2f}; share with g / level >= 0.5 in the window {np.mean(np.array(gw) >= 0.5) if gw else float('nan'):.3f}")
        hits = [e for q in RP.values() if "hytb" in q["tags"] for s, f in q["flows"].items() if s != "sub-ctrl" for e in f["eps"] if e["hit"]]
        L.append(f"- reference, detected episodes: {len(hits)}; max z1 in the window p50 {np.median([e['z1_win'] for e in hits if e['z1_win'] is not None]):.2f}")
        sg = [f["sig_p50"] for q in RP.values() if "hytb" in q["tags"] for s, f in q["flows"].items() if s != "sub-ctrl" and f["sig_p50"] is not None]
        L.append(f"- sigma F1 p50 over the hytb video flows: {np.median(sg):.2f} ms ({len(sg)} flows)")
    else:
        L.append("(needs the replay)")
    L.append("")
    # join
    L += ["## Join runs: alarm starts outside every episode window", ""]
    js = [x for q in RP.values() if "join" in q["tags"] for s, f in q["flows"].items() for x in f["starts"]]
    if js:
        out_ = [x for x in js if not x["in_ep"]]
        z = [x["z1"] for x in out_ if x["z1"] is not None]
        z1s = [x["z1_max_1s"] for x in out_ if x["z1_max_1s"] is not None]
        L += [f"- starts {len(js)}, outside every [a - 1 s, b]: {len(out_)}",
              f"- GT1 P of the outside starts: {np.mean([x['in_g1'] for x in out_]):.3f} ({sum(x['in_g1'] for x in out_)} / {len(out_)}); "
              f"of the starts inside an episode window: {np.mean([x['in_g1'] for x in js if x['in_ep']]):.3f}",
              f"- z1 >= 1 at the start tick: {np.mean(np.array(z) >= 1):.3f} ({len(z)} with a value); z1 p50 {np.median(z):.2f}; "
              f"max z1 in the last 1 s >= 1: {np.mean(np.array(z1s) >= 1):.3f}"]
    else:
        L.append("(needs the replay)")
    (OUT / "rq3.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    OUT = Path(a[a.index("--out") + 1]).resolve()
    N.OUT = OUT
    assert not str(OUT).startswith(("/tmp", str(FP.Q.resolve()))), "output must be outside /tmp and quiclab"
    OUT.mkdir(parents=True, exist_ok=True)
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    {"replay": lambda: replay(jobs), "report": report}[a[0]]()

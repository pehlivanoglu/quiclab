#!/usr/bin/env python3
"""Items A-D + F3 of the user's note (2026-11-21/22) for the QUIC bbr1 B2 set, read-only on every run folder.

    nice -n 19 .venv/bin/python3 simulation/quic/bbr1_ad.py a|f3|c > out.md

a   worked surge per AQM (A2 sburst pfifo / PIE / CoDel r1, client sub-a, the first u = max surge on its egress), bbr1
    next to the testbed (and TCP for reference), per interval (3 s before, first / second half of the surge, 0-3 s and
    3-8 s after): sender bandwidth estimate, pacing rate, cwnd, bytes in flight, application backlog (acks.csv
    stream_buffer_bytes, cc.csv backlog_bytes), video bytes sent / s, delivered / s, lost packets, retransmitted bytes,
    sender-side frame drops (cc.csv dropped_frames); plus (B) the bottleneck queue delay and F1 from the surge start:
    time to queue delay >= 10 / 20 / 40 ms, queue growth in the first 300 ms, F1 at +0.1 / 0.2 / 0.3 / 0.5 s, the
    detector's alarm time and GT3 onset.
f3  per side (testbed, TCP, QUIC bbr, QUIC bbr1) over the 14 stimulus cells, video clients: share of unmasked ticks with
    F3 non-zero / > 0; share of each signal's CUSUM increments in G at every alarm start (sum of s_f from G's last zero
    to the alarm tick, frozen v2-owd fit), median over alarms.
c   keyframe queue peak per egress (calm, p50 of 1 s maxima, stageb_compare) for testbed / TCP / bbr / bbr1 against the
    formula 0.121 x U_video(egress) (keyframe share of a GOP with I/P = 4: 4 / 33; all keyframes at once, no spread).
FLAG: picoquic's BBR (bbr1 included) is not mvfst's BBR.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
QUICLAB = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "simlab"))
import stageb_compare as c  # noqa: E402  (sys.path for scripts/, frozen tick cache)
import stageb  # noqa: E402
import disconnects as D  # noqa: E402
import paths  # noqa: E402
import det_eval as d  # noqa: E402
import frozen  # noqa: E402
import gt1  # noqa: E402

TCPD = paths.resolve(QUICLAB / "simulation" / "runs" / "stageB2-streams" / "streams-matched")
QB = paths.resolve(HERE / "runs" / "quic-b2-matched")
Q1 = paths.resolve(HERE / "runs" / "quic-b2-matched-bbr1")
KF_SHARE = 4 / 33        # keyframe bytes / GOP bytes (I/P = 4, 30 fps, GOP 1 s)


def f(x, n=2):
    return "-" if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))) else f"{x:.{n}f}"


def cells():
    return [(n, tb) for n, tb, _, _ in stageb.runs("matched", "streams")]


def side_dir(side: str, n: str, tb: Path) -> Path:
    return {"testbed": tb, "TCP": TCPD / n, "QUIC bbr": QB / n, "QUIC bbr1": Q1 / n}[side]


# ── A / B ─────────────────────────────────────────────────────────────────

def series(rd: Path, sid: str):
    run = d.Run(rd)
    e0, m0 = D.epochs_us(rd)
    cc = pd.read_csv(run.sender_file(sid, "cc"))
    cc["t"] = (cc.t_us.values - e0) / 1e6
    ak = pd.read_csv(run.sender_file(sid, "acks"), usecols=["mono_us", "stream_buffer_bytes", "bytes_acked_total"])
    ak["t"] = run.t_mono_us(ak.mono_us.values)
    se = pd.read_csv(run.sender_file(sid, "sent"), usecols=["send_mono_us", "bytes"])
    se["t"] = run.t_mono_us(se.send_mono_us.values)
    return run, cc, ak, se


def interval_row(cc, ak, se, a, b) -> dict:
    m = (cc.t >= a) & (cc.t < b)
    k = (ak.t >= a) & (ak.t < b)
    s = (se.t >= a) & (se.t < b)
    dt = b - a
    med = lambda col: float(cc.loc[m, col].median()) if m.any() and col in cc else math.nan  # noqa: E731
    delta = lambda col: float(cc.loc[m, col].iloc[-1] - cc.loc[m, col].iloc[0]) if m.sum() > 1 and col in cc else math.nan  # noqa: E731
    acked = ak.loc[k, "bytes_acked_total"]
    return {"bw_est_mbps": med("bw_est_bps") / 1e6, "pacing_mbps": med("pacing_bps") / 1e6, "cwnd_kB": med("cwnd_bytes") / 1e3,
            "inflight_kB": med("inflight_bytes") / 1e3,
            "stream_buf_kB_p50": float(ak.loc[k, "stream_buffer_bytes"].median()) / 1e3 if k.any() else math.nan,
            "stream_buf_kB_max": float(ak.loc[k, "stream_buffer_bytes"].max()) / 1e3 if k.any() else math.nan,
            "backlog_kB": med("backlog_bytes") / 1e3,
            "sent_mbps": float(se.loc[s, "bytes"].sum()) * 8 / dt / 1e6,
            "delivered_mbps": float(acked.iloc[-1] - acked.iloc[0]) * 8 / dt / 1e6 if len(acked) > 1 else math.nan,
            "lost_pkts": delta("lost_packets"), "retx_kB": delta("retx_bytes") / 1e3, "dropped_frames": delta("dropped_frames")}


def queue_series(run, hopname: str):
    caps = d.capacity_series(run)
    for hop, csv in gt1.router_egresses(run):
        if f"{hop[0]}->{hop[1]}" != hopname:
            continue
        q = pd.read_csv(csv.with_name(csv.stem + "-queue.csv"))
        t = np.array([run.t_mono_us(x / 1000) for x in q.timestamp_mono_ns.values])
        cap = d.value_at(caps[hop], 0.0) * 1e6
        return t, q.queue_backlog_bytes.values * 8 / cap * 1000
    return None, None


def detector_view(run, rd, sid, s0):
    fz = frozen.fz
    tk = pd.read_csv(fz.tick_files(run, "OWD")[sid], usecols=["t", "F1"])
    F1at = {dt: float(np.interp(s0 + dt, tk.t.values, tk.F1.values)) for dt in (0.1, 0.2, 0.3, 0.5)}
    eps = frozen.episodes(rd).get(sid, [])
    alarm = next((x[0] for x in eps if x[0] >= s0 - 1.0), None)
    g = rd / "truth" / "gt3.csv"
    gt = pd.read_csv(g) if g.exists() else pd.DataFrame()
    on = gt[(gt.flow == sid) & (gt.t_on >= s0 - 1.0)].t_on.min() if len(gt) else math.nan
    return F1at, alarm, on


def worked() -> None:
    picks = [("pfifo", "sim-B-A2-sburst-def-pfifo-r1"), ("PIE", "sim-B-A2-sburst-def-pie-r1"), ("CoDel", "sim-B-A2-sburst-def-codel-r1")]
    C = dict(cells())
    sid = "sub-a"
    print("# A / B: worked surges, QUIC bbr1 vs testbed (TCP for reference)\n")
    print("FLAG: picoquic's BBR (bbr1) is not mvfst's BBR. Intervals relative to the surge [s, e]: pre = [s-3, s), "
          "first / second half of the surge, post1 = [e, e+3), post2 = [e+3, e+8). Medians of cc.csv rows unless noted; "
          "sent / delivered = bytes per second over the interval; lost / retx / dropped = increase over the interval.\n")
    for aqm, n in picks:
        tb = C[n]
        W = c.windows(tb)
        egress = next((w for w in W if sid in (w.get("expected") or []) or w.get("target") in ("main", "a")), W[0])
        umax = max(w["u"] for w in W if w["hop"] == egress["hop"])
        w = next(x for x in W if x["hop"] == egress["hop"] and x["u"] == umax and x["end"] - x["start"] >= 5)
        s0, e0_ = w["start"], w["end"]
        mid = (s0 + e0_) / 2
        ivs = [("pre", s0 - 3, s0), ("surge 1st half", s0, mid), ("surge 2nd half", mid, e0_), ("post 0-3 s", e0_, e0_ + 3),
               ("post 3-8 s", e0_ + 3, e0_ + 8)]
        print(f"## {aqm}: {n}, {sid}, surge {s0:.1f}-{e0_:.1f} s on {w['hop']} (u {w['u']}, extra {w.get('extra_mbps')} Mb/s)\n")
        keys = ["bw_est_mbps", "pacing_mbps", "cwnd_kB", "inflight_kB", "stream_buf_kB_p50", "stream_buf_kB_max", "backlog_kB",
                "sent_mbps", "delivered_mbps", "lost_pkts", "retx_kB", "dropped_frames"]
        bview = []
        for side in ("testbed", "QUIC bbr1", "TCP"):
            rd = side_dir(side, n, tb)
            run, cc, ak, se = series(rd, sid)
            rows = [(lab, interval_row(cc, ak, se, a, b)) for lab, a, b in ivs]
            print(f"### {side}\n\n| interval | " + " | ".join(keys) + " |\n|---|" + "---|" * len(keys))
            for lab, r in rows:
                print(f"| {lab} | " + " | ".join(f(r[k], 2) for k in keys) + " |")
            print()
            tq, qd = queue_series(run, w["hop"])
            F1at, alarm, on = detector_view(run, rd, sid, s0)
            if tq is not None:
                m = tq >= s0
                tt, qq = tq[m] - s0, qd[m]
                cross = {th: next((float(x) for x, y in zip(tt, qq) if y >= th), math.nan) for th in (10, 20, 40)}
                g300 = float(np.interp(0.3, tt, qq) - np.interp(0.0, tt, qq))
                qmax = float(qq[tt <= (e0_ - s0)].max())
            else:
                cross, g300, qmax = {}, math.nan, math.nan
            bview.append((side, cross, g300, qmax, F1at, alarm, on))
        print("### B: from the surge start (s = 0)\n")
        print("| side | queue >= 10 / 20 / 40 ms at (s) | queue growth first 300 ms (ms) | queue max in surge (ms) | F1 at +0.1 / 0.2 / 0.3 / 0.5 s (ms) | GT3 onset (s) | alarm (s) | alarm - GT3 onset (ms) |")
        print("|---|---|---|---|---|---|---|---|")
        for side, cross, g300, qmax, F1at, alarm, on in bview:
            print(f"| {side} | {' / '.join(f(cross.get(t), 3) for t in (10, 20, 40))} | {f(g300, 1)} | {f(qmax, 1)} | "
                  f"{' / '.join(f(F1at[k], 1) for k in (0.1, 0.2, 0.3, 0.5))} | {f(on - s0, 3) if not math.isnan(on) else '-'} | "
                  f"{f(alarm - s0, 3) if alarm is not None else '-'} | {f(1000 * (alarm - on), 0) if alarm is not None and not math.isnan(on) else '-'} |")
        print()


# ── F3 ────────────────────────────────────────────────────────────────────

def f3_side(rd: Path) -> dict:
    run = d.Run(rd)
    fz = frozen.fz
    fit = fz.FROZEN["OWD"]
    fz.s3.FLOORS.clear(); fz.s3.FLOORS.update(fit["floors"])
    fz.s3.FIXED_STATS.clear(); fz.s3.FIXED_STATS.update(fit["stats"])
    label = fz.LABEL["v2"] + " +hold gate:level+cap"
    nz = pos = tot = 0
    shares = []
    eps = frozen.episodes(rd)
    for s, fpath in fz.tick_files(run, "OWD").items():
        if s == c.CTRL:
            continue
        df = fz.s3.load_flow(fpath)
        ok = ~df.masked.astype(bool).values & ~df.no_data.astype(bool).values & (df.t.values >= d.WARMUP_S)
        f3 = df.F3.values
        good = ok & ~np.isnan(f3)
        tot += int(good.sum()); nz += int((good & (np.abs(f3) > 1e-12)).sum()); pos += int((good & (f3 > 1e-12)).sum())
        r = fz.s3.run_cusum(df, label, fit["g_ref"]["v2"], False)
        t = np.asarray(r["t"], float)
        G = np.asarray(r["G"], float)
        sf = {k: np.nan_to_num(np.asarray(v, float)) for k, v in r["s_f"].items()}
        for a in [x[0] for x in eps.get(s, []) if x[0] >= d.WARMUP_S]:
            k = int(np.searchsorted(t, a, side="left"))
            if k >= len(t):
                continue
            j = k
            while j > 0 and G[j - 1] > 0:
                j -= 1
            # Only the terms the frozen sum adds to G (shadow_v2_step3.py:240-241): s_F1 + s_F2 + s_F3 + the gated,
            # capped loss term. F4 enters only the hold rule; s_f["L"] is the loss signal before gate and cap. The
            # loss term actually added is not returned, so it is G's increment minus s_F1 + s_F2 + s_F3 on the ticks
            # where G moved (inside (last zero, alarm] G > 0, so dG = s_k there; dG = 0 only on hold-zeroed ticks).
            w = slice(j, k + 1)
            dG = np.diff(np.concatenate([[G[j - 1] if j > 0 else 0.0], G[w]]))
            s123 = sf["F1"][w] + sf["F2"][w] + sf["F3"][w]
            contrib = {key: float(np.clip(sf[key][w], 0, None).sum()) for key in ("F1", "F2", "F3")}
            contrib["L"] = float(np.clip(np.where(dG != 0, dG - s123, 0.0), 0, None).sum())
            T = sum(contrib.values())
            if T > 0:
                shares.append({key: v / T for key, v in contrib.items()})
    keys = sorted({k for sh in shares for k in sh})
    return {"ticks": tot, "f3_nonzero": nz / tot if tot else math.nan, "f3_pos": pos / tot if tot else math.nan,
            "alarms": len(shares), "share_med": {k: float(np.median([sh.get(k, 0.0) for sh in shares])) for k in keys} if shares else {},
            "share_mean": {k: float(np.mean([sh.get(k, 0.0) for sh in shares])) for k in keys} if shares else {},
            "f3_zero_share_alarms": float(np.mean([sh.get("F3", 0.0) < 0.01 for sh in shares])) if shares else math.nan}


def f3() -> None:
    print("# F3 (sender backlog / inflight growth signal): how much it acts, testbed vs simulation\n")
    print("F3 = growth of P = inflight + sender stream buffer over W_G ticks, per delivered rate (scripts/shadow_v2_step1.py). "
          "Ticks: unmasked, with data, after warm-up, video clients, the 14 stimulus cells. Alarm shares: the frozen v2-owd "
          "CUSUM's per-signal increments s_f (clipped at 0) summed from G's last zero to the alarm tick, as a share of their "
          "total; only the terms the sum adds to G (s_F1 + s_F2 + s_F3 + the gated, capped loss term L, taken as G's increment "
          "minus s_F1 + s_F2 + s_F3 where G moved; F4 is not in the sum, it only feeds the hold rule); median and mean over alarms. FLAG: picoquic's BBR is not mvfst's BBR.\n")
    print("| side | ticks | F3 non-zero | F3 > 0 | alarms | share in G at alarm start, median: F1 / F2 / F3 / L | mean: F1 / F2 / F3 / L | alarms with F3 share < 1 % |")
    print("|---|---|---|---|---|---|---|---|")
    stim = [(n, tb) for n, tb in cells() if "calm" not in n]
    for side in ("testbed", "TCP", "QUIC bbr", "QUIC bbr1"):
        agg = {"ticks": 0, "nz": 0.0, "pos": 0.0, "shares": [], "zero": []}
        rows = [f3_side(side_dir(side, n, tb)) for n, tb in stim]
        T = sum(r["ticks"] for r in rows)
        nz = sum(r["f3_nonzero"] * r["ticks"] for r in rows if r["ticks"]) / T
        po = sum(r["f3_pos"] * r["ticks"] for r in rows if r["ticks"]) / T
        A = sum(r["alarms"] for r in rows)
        keys = ["F1", "F2", "F3", "L"]
        wmed = {k: np.average([r["share_med"].get(k, 0) for r in rows if r["alarms"]], weights=[r["alarms"] for r in rows if r["alarms"]]) for k in keys}
        wmean = {k: np.average([r["share_mean"].get(k, 0) for r in rows if r["alarms"]], weights=[r["alarms"] for r in rows if r["alarms"]]) for k in keys}
        z = np.average([r["f3_zero_share_alarms"] for r in rows if r["alarms"]], weights=[r["alarms"] for r in rows if r["alarms"]])
        print(f"| {side} | {T} | {f(nz, 3)} | {f(po, 3)} | {A} | {' / '.join(f(wmed[k], 2) for k in keys)} | "
              f"{' / '.join(f(wmean[k], 2) for k in keys)} | {f(z, 2)} |")
    print("\n(median per cell weighted by its alarm count; 'L' = the gated, capped loss term added to G)")


# ── C: keyframe peak vs formula ───────────────────────────────────────────

def u_video(rd: Path) -> dict:
    import yaml
    plan = json.loads((rd / "v3-plan.json").read_text())
    eg = plan["egress"]
    topo = yaml.safe_load((rd / "topology.yaml").read_text())
    rate = {s: float(v["rate_kbps"]) / 1000 for s, v in topo["subscribers"].items()}
    out = {}
    for name, e in (eg.items() if isinstance(eg, dict) else []):
        cl = [x for x in e.get("clients", []) if x in rate]
        if cl:
            out[e["hop"]] = sum(rate[x] for x in cl) / float(e["C_e_mbps"])
    return out


def kfpeak() -> None:
    rows = {"testbed": {}, "TCP": {}}
    for r in map(json.loads, (QUICLAB / "reports" / "sim-stageB2-streams" / "rows-matched.jsonl").read_text().splitlines()):
        rows["testbed"][r["name"]] = r["testbed"]; rows["TCP"][r["name"]] = r["sim"]
    for lab, fn in (("QUIC bbr", "rows-matched.jsonl"), ("QUIC bbr1", "rows-matched-bbr1.jsonl")):
        rows[lab] = {r["name"]: r["sim"] for r in map(json.loads, (QUICLAB / "reports" / "sim-quic" / "b2" / fn).read_text().splitlines()) if "sim" in r}
    print("# C: keyframe queue peak in calm time per egress (p50 of 1 s maxima, ms) against the formula 0.121 x U_video\n")
    print("Formula: all clients' keyframes (4 / 33 = 12.1 % of a GOP's bytes) arrive at once and drain at C_e: peak = "
          "0.121 s x U_video(egress), U_video = sum of the egress's clients' video rates / C_e (no pacing spread, no "
          "wire overhead): an upper bound; the measured peak is lower by the pacing spread.\n")
    print("| cell | egress | U_video | formula ms | testbed | TCP | QUIC bbr | QUIC bbr1 |\n|---|---|---|---|---|---|---|---|")
    ratio = {k: [] for k in ("testbed", "TCP", "QUIC bbr", "QUIC bbr1")}
    for n, tb in cells():
        U = u_video(tb)
        egs = rows["testbed"].get(n, {}).get("q_peak", {})
        for eg in egs:
            fm = 121.2 * U.get(eg, math.nan)
            vals = [rows[s].get(n, {}).get("q_peak", {}).get(eg, {}).get("p50", math.nan) for s in ratio]
            for s, v in zip(ratio, vals):
                if fm and not math.isnan(fm) and not math.isnan(v):
                    ratio[s].append(v / fm)
            print(f"| {n.removeprefix('sim-B-')} | {eg} | {f(U.get(eg, math.nan), 3)} | {f(fm, 1)} | " + " | ".join(f(v, 2) for v in vals) + " |")
    print("\nMedian measured / formula over all egresses: " + ", ".join(f"{s} {f(float(np.median(v)), 2)}" for s, v in ratio.items() if v))


if __name__ == "__main__":
    {"a": worked, "f3": f3, "c": kfpeak}[sys.argv[1]]()

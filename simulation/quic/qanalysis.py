#!/usr/bin/env python3
"""QUIC B2 follow-up analysis (user 2026-11-21), read-only on every run folder (testbed K1 counterparts included).

    nice -n 19 .venv/bin/python3 simulation/quic/qanalysis.py stalls|phase|causes|retx|q6 > out.md
    nice -n 19 .venv/bin/python3 simulation/quic/qanalysis.py q7 <scratch dir> > out.md

Sides: testbed (mvfst, .runs/2026-11-16_0105_v4-K1), TCP stand-in (stageB2-streams/streams-matched), QUIC
(simulation/quic/runs/quic-b2-matched, --qack matched). FLAG: picoquic's BBR is not mvfst's BBR; ACK policy = recorded
patch matched to the testbed.

stalls  receive gaps between completely received frames (clients/<sid>-frames.csv recv_us, run clock): per cell and
        side gaps >= 2 s (count, clients, longest), longest gap per client (median / p90 / max), how long after the end
        of the surge it started in the longest gap closes (window with the latest start at or before the gap start,
        ending at most 3 s before it).
phase   raw phase timelines (acks.csv phase, the controller's own state per ACK row) for three clients per side.
causes  per tick (frozen OWD ticks, calm time as stageb_compare.f1): F1 by the QUIC sender's phase at that tick; per
        GT3 episode (truth/gt3.csv, the gt_score hit rule: an alarm start in [t_on - PRE_ONSET_LEAD_S,
        min(t_end, t_on + SEARCH_S)]): hit / missed by the phase share over the episode.
retx    item 8 windows: offered minus planned against the QUIC senders' retransmitted bytes and header overhead
        (cc.csv retx_bytes, bytes_sent, app_bytes deltas over [start + 0.5 s, end]).
q6      detector inputs per pair: (a) OWD coverage (packets_timed / packets_sent) and min OWD; (b) ACK rows per data
        packet, inter-ACK gap p50 / p90; (c) lost packets per client-minute in stimulus windows (cc.csv lost_packets);
        (d) stream_buffer_bytes p50 / p90 in stimulus windows (acks.csv).
q7      fast scoring path on two QUIC runs (pfifo, CoDel): a copy (router-trace left out) in <scratch>/quic-b2-matched
        (same parent name: the tick files are found read-only), fastscore.light_score, compared with the frozen path's
        truth/gt3.csv, truth/gt3-labels.csv (bytes) and the SETS rows (reports/sim-quic/b2/rows-matched.jsonl, JSON).
"""

from __future__ import annotations

import json
import math
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
QUICLAB = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "simlab"))
import stageb_compare  # noqa: E402,F401  (paths: scripts/, frozen tick cache patch)
import stageb  # noqa: E402
import disconnects as D  # noqa: E402

import paths  # noqa: E402  (quiclab first, else the external disk; user 2026-11-21)
TCPD = paths.resolve(QUICLAB / "simulation" / "runs" / "stageB2-streams" / "streams-matched")
QD = paths.resolve(HERE / "runs" / __import__("os").environ.get("QUIC_SET", "quic-b2-matched"))   # QUIC_SET: another QUIC set (bbr1)


def cells():
    return [(n, tb, TCPD / n, QD / n) for n, tb, _, _ in stageb.runs("matched", "streams")]


def wins(rd: Path) -> list[dict]:
    p = rd / "grouping" / "windows.json"
    return json.loads(p.read_text()) if p.exists() else []


def recv_times(rd: Path) -> dict[str, np.ndarray]:
    e0, _ = D.epochs_us(rd)
    out = {}
    for f in sorted((rd / "clients").glob("*-frames.csv")):
        out[f.name.removesuffix("-frames.csv")] = np.sort(
            (pd.read_csv(f, usecols=["recv_us"])["recv_us"].to_numpy(float) - e0) / 1e6)
    return out


def surge(W, t0):
    c = [w for w in W if w["start"] <= t0 and w["end"] >= t0 - 3.0]
    return max(c, key=lambda w: w["start"]) if c else None


def f(x, n=2):
    return "-" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.{n}f}"


# ── 1. stalls ──────────────────────────────────────────────────────────────

def stall_stats(rd: Path, W) -> dict:
    T = recv_times(rd)
    longest, n2, cl2, past = [], 0, set(), []
    best = None
    for sid, t in T.items():
        if len(t) < 2:
            continue
        g = np.diff(t)
        k = int(g.argmax())
        longest.append(float(g[k]))
        big = np.flatnonzero(g >= 2.0)
        n2 += len(big)
        if len(big):
            cl2.add(sid)
            w = surge(W, float(t[k]))
            if w:
                past.append(float(t[k + 1]) - w["end"])
        if best is None or g[k] > best[2]:
            best = (float(t[k]), float(t[k + 1]), float(g[k]), sid)
    w = surge(W, best[0]) if best else None
    return {"n2": n2, "clients2": len(cl2), "clients": len(T), "longest": longest,
            "max": best[2] if best else None, "max_past": (best[1] - w["end"]) if (best and w) else None,
            "past": past}


def stalls() -> None:
    print("# Receive stalls on the 22 B2 cells: testbed (mvfst) vs TCP stand-in vs QUIC (matched ACK)\n")
    print("Gap = time between consecutive completely received frames (clients/<sid>-frames.csv), all clients incl. "
          "sub-ctrl. 'past surge' = gap end - end of the surge window the gap started in (negative = closed inside "
          "the surge). FLAG: picoquic's BBR is not mvfst's BBR.\n")
    print("| cell | side | gaps >= 2 s | clients with one | longest gap s | longest per client p50 / p90 / max | longest gap closes past surge end s | median past surge end (clients with a >= 2 s gap) |")
    print("|---|---|---|---|---|---|---|---|")
    pool = {s: {"n2": 0, "c2": 0, "c": 0, "longest": [], "past": [], "max_past": []} for s in ("testbed", "TCP", "QUIC")}
    for n, tb, tc, q in cells():
        W = wins(tb)
        for side, rd in (("testbed", tb), ("TCP", tc), ("QUIC", q)):
            s = stall_stats(rd, W)
            L = np.array(s["longest"])
            P = pool[side]
            P["n2"] += s["n2"]; P["c2"] += s["clients2"]; P["c"] += s["clients"]; P["longest"] += s["longest"]
            P["past"] += s["past"]
            if s["max_past"] is not None and s["max"] >= 2.0:
                P["max_past"].append(s["max_past"])
            print(f"| {n.removeprefix('sim-B-')} | {side} | {s['n2']} | {s['clients2']} / {s['clients']} | {f(s['max'])} | "
                  f"{f(np.median(L))} / {f(np.percentile(L, 90))} / {f(L.max())} | "
                  f"{f(s['max_past']) if s['max'] and s['max'] >= 2.0 else '(< 2 s)'} | {f(np.median(s['past'])) if s['past'] else '-'} |")
    print("\n## Pooled over the 22 cells\n")
    print("| side | gaps >= 2 s | clients with one | longest per client p50 / p90 / max s | past surge end of the cells' longest gaps p50 / max s | past surge end, clients with a >= 2 s gap, p50 / p90 s |")
    print("|---|---|---|---|---|---|")
    for side, P in pool.items():
        L = np.array(P["longest"])
        mp, pa = np.array(P["max_past"]), np.array(P["past"])
        print(f"| {side} | {P['n2']} | {P['c2']} / {P['c']} | {f(np.median(L))} / {f(np.percentile(L, 90))} / {f(L.max())} | "
              f"{f(np.median(mp)) if len(mp) else '-'} / {f(mp.max()) if len(mp) else '-'} | "
              f"{f(np.median(pa)) if len(pa) else '-'} / {f(np.percentile(pa, 90)) if len(pa) else '-'} |")


# ── 2. phase timelines ─────────────────────────────────────────────────────

def phase_runs(rd: Path, sid: str):
    import det_eval as d
    run = d.Run(rd)
    a = pd.read_csv(run.sender_file(sid, "acks"), usecols=["mono_us", "phase", "app_limited"])
    t = run.t_mono_us(a.mono_us.values)
    ph = a.phase.values
    cut = np.flatnonzero(ph[1:] != ph[:-1]) + 1
    idx = np.r_[0, cut]
    end = np.r_[cut, len(ph)]
    return [(ph[i], float(t[i]), float(t[j - 1]), float(a.app_limited.values[i:j].mean()), j - i) for i, j in zip(idx, end)]


def phase() -> None:
    print("# Raw BBR phase timelines (acks.csv phase per ACK row; QUIC: picoquic state mapped by video_quic.h bbrPhase, "
          "0 startup / 1 drain / 2-5 probe_bw / 6 probe_rtt / 7 startup_long_rtt / 8 startup_resume -> startup)\n")
    pick = [("sim-B-A1-calm-base-pfifo-r1", "sub-a"), ("sim-B-A2-sburst-def-pfifo-r1", "sub-a"),
            ("sim-B-G1-sburst-n16-pfifo-r1", "sub-01")]
    C = {n: (tb, tc, q) for n, tb, tc, q in cells()}
    for n, sid in pick:
        tb, tc, q = C[n]
        W = wins(tb)
        print(f"## {n} {sid} (stimulus windows: {', '.join(f'{w['start']:.0f}-{w['end']:.0f}' for w in W[:8])}{' ...' if len(W) > 8 else ''})\n")
        for side, rd in (("testbed", tb), ("TCP", tc), ("QUIC", q)):
            R = phase_runs(rd, sid)
            tot = {}
            for p, a, b, al, k in R:
                tot[p] = tot.get(p, 0) + (b - a)
            re = sum(1 for (p0, *_), (p1, *_) in zip(R, R[1:]) if p0 != "startup" and p1 == "startup")
            print(f"- **{side}**: {len(R)} segments; time per phase (s): " + ", ".join(f"{k} {v:.1f}" for k, v in sorted(tot.items()))
                  + f"; entries into startup after leaving it: {re}")
            print("  first segments: " + "; ".join(f"{p} {a:.2f}-{b:.2f} s (app-limited {al:.2f}, {k} rows)" for p, a, b, al, k in R[:10]))
            long_st = [x for x in R if x[0] == "startup" and x[2] - x[1] > 5][:5]
            if long_st:
                print("  startup segments > 5 s: " + "; ".join(f"{a:.1f}-{b:.1f} s (app-limited {al:.2f})" for p, a, b, al, k in long_st))
        print()


# ── 3. causes ──────────────────────────────────────────────────────────────

def phase_at(rd: Path, sid: str, t: np.ndarray):
    import det_eval as d
    run = d.Run(rd)
    a = pd.read_csv(run.sender_file(sid, "acks"), usecols=["mono_us", "phase", "app_limited"])
    ta = run.t_mono_us(a.mono_us.values)
    i = np.clip(np.searchsorted(ta, t, side="right") - 1, 0, len(ta) - 1)
    return a.phase.values[i], a.app_limited.values[i]


def causes() -> None:
    import det_eval as d
    import frozen
    import stageb_compare as c
    print("# Do the calm F1 and the GT3 misses follow from the phase? (QUIC B2, same clients, same times)\n")
    print("## Calm-time F1 (frozen OWD ticks, the stageb_compare f1 mask) by the sender's phase at the tick\n")
    print("| cell | QUIC ticks startup / probe_bw / other | F1 mean startup | F1 mean probe_bw | F1 mean all (QUIC) | testbed F1 mean |")
    print("|---|---|---|---|---|---|")
    allp = {}
    for n, tb, tc, q in cells():
        run = d.Run(q)
        W = c.windows(q)
        ticks = frozen.fz.tick_files(run, "OWD")
        by = {}
        for s in run.subs:
            if s == c.CTRL:
                continue
            tk = pd.read_csv(ticks[s], usecols=["t", "F1", "masked", "no_data"])
            m = c.calm_mask(tk.t.values, W, run.duration) & ~tk.masked.astype(bool).values & ~tk.no_data.astype(bool).values
            m &= ~np.isnan(tk.F1.values)
            ph, _ = phase_at(q, s, tk.t.values[m])
            for p, v in zip(ph, tk.F1.values[m]):
                by.setdefault(p, []).append(v)
                allp.setdefault(p, []).append(v)
        tbr = json.loads(next(x for x in (QUICLAB / "reports" / "sim-stageB2-streams" / "rows-matched.jsonl").read_text().splitlines()
                              if json.loads(x)["name"] == n))["testbed"]["f1_mean"]
        cnt = lambda k: len(by.get(k, []))  # noqa: E731
        allv = np.concatenate([np.array(v) for v in by.values()]) if by else np.array([])
        print(f"| {n.removeprefix('sim-B-')} | {cnt('startup')} / {cnt('probe_bw')} / {sum(len(v) for k, v in by.items() if k not in ('startup', 'probe_bw'))} | "
              f"{f(np.mean(by['startup'])) if by.get('startup') else '-'} | {f(np.mean(by['probe_bw'])) if by.get('probe_bw') else '-'} | "
              f"{f(allv.mean()) if len(allv) else '-'} | {f(tbr)} |")
    print("\nPooled: " + ", ".join(f"{k}: {len(v)} ticks, F1 mean {np.mean(v):.2f}" for k, v in sorted(allp.items())) + "\n")
    print("## GT3 episodes (source A) hit / missed by the frozen v2-owd alarms, by the QUIC sender's phase during the episode\n")
    print("| cell | episodes | missed | startup share, hit episodes | startup share, missed episodes | missed: mean loss_rate / peak_q ms | hit: mean loss_rate / peak_q ms |")
    print("|---|---|---|---|---|---|---|")
    tot = {"hit": [], "miss": []}
    for n, tb, tc, q in cells():
        g = q / "truth" / "gt3.csv"
        if not g.exists() or g.stat().st_size < 100:
            continue
        gt = pd.read_csv(g)
        if not len(gt):
            continue
        al = json.loads((q / "sim" / "episodes-v2-owd.json").read_text())
        hit, miss = [], []
        for _, e in gt.iterrows():
            a, b = float(e.t_on), float(e.t_end)
            if a < d.WARMUP_S:
                continue
            lo, hi = a - d.PRE_ONSET_LEAD_S, min(b, a + d.SEARCH_S)
            ok = any(lo <= x[0] <= hi for x in al.get(e.flow, []) if x[0] >= d.WARMUP_S)
            ph, _ = phase_at(q, e.flow, np.linspace(a, b, 50))
            rec = (float(np.mean(ph == "startup")), float(e.loss_rate), float(e.peak_q))
            (hit if ok else miss).append(rec)
        tot["hit"] += hit; tot["miss"] += miss
        m = lambda L, i: f(np.mean([x[i] for x in L])) if L else "-"  # noqa: E731
        print(f"| {n.removeprefix('sim-B-')} | {len(hit) + len(miss)} | {len(miss)} | {m(hit, 0)} | {m(miss, 0)} | "
              f"{m(miss, 1)} / {m(miss, 2)} | {m(hit, 1)} / {m(hit, 2)} |")
    m = lambda L, i: f(np.mean([x[i] for x in L])) if L else "-"  # noqa: E731
    print(f"\nPooled: {len(tot['hit'])} hit, {len(tot['miss'])} missed; startup share hit {m(tot['hit'], 0)} vs missed "
          f"{m(tot['miss'], 0)}; loss_rate hit {m(tot['hit'], 1)} vs missed {m(tot['miss'], 1)}; peak_q hit {m(tot['hit'], 2)} "
          f"vs missed {m(tot['miss'], 2)} ms")


# ── 4. retransmissions behind the item 8 flag ─────────────────────────────

def cc_delta(rd: Path, sid: str, a: float, b: float, cols) -> dict:
    e0, _ = D.epochs_us(rd)
    pub = next((rd / "publishers").iterdir())
    cc = pd.read_csv(pub / f"{sid}-cc.csv", usecols=["t_us", *cols])
    t = (cc.t_us.values - e0) / 1e6
    i, j = np.searchsorted(t, a), np.searchsorted(t, b, side="right") - 1
    if i >= len(t) or j <= i:
        return {k: 0.0 for k in cols}
    return {k: float(cc[k].values[j] - cc[k].values[i]) for k in cols}


def retx() -> None:
    print("# Item 8 (offered / planned load in stimulus windows): what the extra QUIC load is\n")
    print("Per flagged window: offered - planned (Mb/s) against the QUIC video senders' retransmitted stream bytes and "
          "their total overhead (bytes_sent - app_bytes) over [start + 0.5 s, end], all clients behind the egress (the "
          "G1 cells and the 300 run have one leaf). Same quantities for TCP on the same window.\n")
    print("| run | window | u | planned Mb/s | offered Mb/s | excess Mb/s | QUIC retx Mb/s | QUIC bytes_sent - app_bytes Mb/s | TCP retx Mb/s (same window, B2 TCP) |")
    print("|---|---|---|---|---|---|---|---|---|")
    targets = [(QD / n, TCPD / n) for n in ("sim-B-G1-sburst-n16-pfifo-r1", "sim-B-G1-sburst-n16-pfifo-r2",
                                              "sim-B-G1-sburst-n24-pfifo-r1", "sim-B-G1-sburst-n24-pfifo-r2")]
    targets.append((paths.resolve(HERE / "runs" / "quic-scale" / "sim-Cs-G1-sburst-n300-pfifo-r1-fast"),
                    paths.resolve(QUICLAB / "simulation" / "runs" / "scale300" / "sim-Cs-G1-sburst-n300-pfifo-r1-fast")))
    hl = {p.name: p for p in (QUICLAB / "reports" / "sim-quic" / "b2").glob("health-lite-*.json")}
    for q, tcp in targets:
        h = hl.get(f"health-lite-{q.name}.json")
        hj = json.loads(h.read_text()) if h else json.loads((QUICLAB / "reports" / "sim-quic" / "scale" / "quic-n300-health-lite.json").read_text())
        W = {round(w["start"], 3): w for w in wins(q)}
        subs = sorted(p.name.removesuffix("-cc.csv") for p in next((q / "publishers").iterdir()).glob("*-cc.csv"))
        for o in hj["8_stimulus_load"].get("out_of_tolerance", [])[:6]:
            w = W.get(round(o["start"], 3)) or min(W.values(), key=lambda x: abs(x["start"] - o["start"]))
            a, b = w["start"] + 0.5, w["end"]
            dur = b - a
            qr = [cc_delta(q, s, a, b, ["retx_bytes", "bytes_sent", "app_bytes"]) for s in subs]
            rx = sum(x["retx_bytes"] for x in qr) * 8 / dur / 1e6
            ov = sum(x["bytes_sent"] - x["app_bytes"] for x in qr) * 8 / dur / 1e6
            tr = sum(cc_delta(tcp, s, a, b, ["retx_bytes"])["retx_bytes"] for s in subs) * 8 / dur / 1e6
            print(f"| {q.name.removeprefix('sim-')} | {w['start']:.1f}-{w['end']:.1f} | {o['u']} | {o['planned_mbps']:.1f} | "
                  f"{o['offered_mbps']:.1f} | {o['offered_mbps'] - o['planned_mbps']:.1f} | {rx:.1f} | {ov:.1f} | {tr:.1f} |")


# ── 5. Q6 ─────────────────────────────────────────────────────────────────

def q6_side(rd: Path, W) -> dict:
    import det_eval as d
    run = d.Run(rd)
    e0, m0 = D.epochs_us(rd)
    out = {"cov": [], "owdmin": [], "ackpp": [], "gap50": [], "gap90": [], "loss": [], "buf50": [], "buf90": []}
    win_s = sum(w["end"] - w["start"] for w in W)
    for s in run.subs:
        o = pd.read_csv(run.sender_file(s, "owd"), usecols=["packets_sent", "packets_timed", "owd_min_us"])
        if o.packets_sent.sum():
            out["cov"].append(o.packets_timed.sum() / o.packets_sent.sum())
        v = pd.to_numeric(o.owd_min_us, errors="coerce").dropna()
        if len(v):
            out["owdmin"].append(v.min() / 1000)
        a = pd.read_csv(run.sender_file(s, "acks"), usecols=["mono_us", "stream_buffer_bytes"])
        nsent = sum(1 for _ in open(run.sender_file(s, "sent"))) - 1
        if nsent > 0:
            out["ackpp"].append(len(a) / nsent)
        g = np.diff(a.mono_us.values) / 1000
        if len(g):
            out["gap50"].append(np.percentile(g, 50)); out["gap90"].append(np.percentile(g, 90))
        if W:
            ta = run.t_mono_us(a.mono_us.values)
            inw = np.zeros(len(ta), bool)
            for w in W:
                inw |= (ta >= w["start"]) & (ta <= w["end"])
            if inw.any():
                bb = a.stream_buffer_bytes.values[inw]
                out["buf50"].append(np.percentile(bb, 50)); out["buf90"].append(np.percentile(bb, 90))
            lost = sum(cc_delta(rd, s, w["start"], w["end"], ["lost_packets"])["lost_packets"] for w in W)
            out["loss"].append(lost / (win_s / 60) if win_s else math.nan)
    return out


def q6() -> None:
    print("# Q6: detector inputs, testbed vs TCP stand-in vs QUIC (numbers only, no condition)\n")
    print("Per pair the median over the pair's clients (sub-ctrl included); (a) coverage = packets_timed / packets_sent "
          "(owd.csv), min OWD over the run (ms); (b) ACK rows per data packet (acks.csv rows / sent.csv rows), inter-ACK "
          "gap p50 / p90 (ms); (c) lost packets per client-minute in stimulus windows (cc.csv lost_packets); (d) "
          "stream_buffer_bytes p50 / p90 in stimulus windows (acks.csv). User decision: Q6 (a) coverage >= 0.96 "
          "(emulation low end); (b)-(d) no condition.\n")
    print("| cell | side | (a) coverage min / median | (a) min OWD ms | (b) ACK rows / packet | (b) inter-ACK p50 / p90 ms | (c) lost / client-min | (d) backlog p50 / p90 B |")
    print("|---|---|---|---|---|---|---|---|")
    pool = {}
    for n, tb, tc, q in cells():
        W = wins(tb)
        for side, rd in (("testbed", tb), ("TCP", tc), ("QUIC", q)):
            o = q6_side(rd, W)
            P = pool.setdefault(side, {k: [] for k in o})
            for k, v in o.items():
                P[k] += list(v)
            md = lambda k: np.median(o[k]) if o[k] else math.nan  # noqa: E731
            print(f"| {n.removeprefix('sim-B-')} | {side} | {f(min(o['cov']) if o['cov'] else math.nan, 3)} / {f(md('cov'), 3)} | "
                  f"{f(md('owdmin'))} | {f(md('ackpp'), 3)} | {f(md('gap50'), 1)} / {f(md('gap90'), 1)} | "
                  f"{f(md('loss'), 1) if W else '-'} | {f(md('buf50'), 0) if W else '-'} / {f(md('buf90'), 0) if W else '-'} |")
    print("\n## Pooled over all clients of the 22 pairs (median; coverage also min)\n")
    print("| side | coverage min / median | ACK rows / packet | inter-ACK p50 / p90 ms | lost / client-min (stimulus pairs) | backlog p50 / p90 B |")
    print("|---|---|---|---|---|---|")
    for side, P in pool.items():
        md = lambda k: np.median(P[k]) if P[k] else math.nan  # noqa: E731
        print(f"| {side} | {f(min(P['cov']), 3)} / {f(md('cov'), 3)} | {f(md('ackpp'), 3)} | {f(md('gap50'), 1)} / {f(md('gap90'), 1)} | "
              f"{f(md('loss'), 1)} | {f(md('buf50'), 0)} / {f(md('buf90'), 0)} |")


# ── 6. Q7 ─────────────────────────────────────────────────────────────────

def q7(scratch: Path) -> None:
    import fastscore
    tag = QD.name.removeprefix("quic-b2-")   # rows-<tag>.jsonl of the same QUIC set (matched / matched-bbr1)
    rows = {r["name"]: r for r in map(json.loads, (QUICLAB / "reports" / "sim-quic" / "b2" / f"rows-{tag}.jsonl").read_text().splitlines())}
    print(f"# Q7: fast scoring path on QUIC runs of {QD.name} (copy in scratch; originals untouched)\n")
    print("| run | truth/gt3.csv | truth/gt3-labels.csv | GT3 summary line | SETS rows (JSON) |\n|---|---|---|---|---|")
    for n in ("sim-B-A2-sburst-def-pfifo-r1", "sim-B-A2-sburst-def-codel-r1", "sim-B-A4-hhier-def-pfifo-r1"):
        src = QD / n
        dst = scratch / QD.name / n   # same parent name as the original: its tick files are found read-only
        shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(src, dst, ignore=shutil.ignore_patterns("router-trace", "truth"))
        (dst / "truth").mkdir()
        tb = Path(json.loads((src / "sim" / "meta.json").read_text())["testbed_run"])
        line, sets = fastscore.light_score(dst, tb)
        same = lambda p: (dst / p).read_bytes() == (src / p).read_bytes()  # noqa: E731
        ref_line = json.loads((src / "sim" / "scored.json").read_text())["gt3"]
        js = lambda x: json.dumps(x, sort_keys=True, default=str)  # noqa: E731
        print(f"| {n} | {'identical' if same('truth/gt3.csv') else 'DIFFERS'} | {'identical' if same('truth/gt3-labels.csv') else 'DIFFERS'} | "
              f"{'identical' if line.strip() == ref_line.strip() else 'DIFFERS: ' + line[:60]} | "
              f"{'identical' if js(sets) == js(rows[n]['sim']['sets']) else 'DIFFERS'} |", flush=True)


# ── 7. calm-time noise split (option 0, user 2026-11-21) ──────────────────

KF_TICKS = 3   # keyframe window: ticks whose time lies within 3 ticks (~99 ms) after a keyframe write (B2 4.3 rule)


def noise_side(rd: Path) -> dict:
    import det_eval as d
    import frozen
    import stageb_compare as c
    run = d.Run(rd)
    e0, _ = D.epochs_us(rd)
    W = c.windows(rd)
    ticks = frozen.fz.tick_files(run, "OWD")
    kfv, btv = [], []
    for s in run.subs:
        if s == c.CTRL:
            continue
        tk = pd.read_csv(ticks[s], usecols=["t", "F1", "masked", "no_data"])
        m = c.calm_mask(tk.t.values, W, run.duration) & ~tk.masked.astype(bool).values & ~tk.no_data.astype(bool).values
        m &= ~np.isnan(tk.F1.values)
        t, x = tk.t.values[m], tk.F1.values[m]
        if not len(t):
            continue
        tick = float(np.median(np.diff(tk.t.values)))
        fr = pd.read_csv(run.sender_file(s, "frames"), usecols=["keyframe", "write_us"])
        kf = np.sort((fr.write_us.values[fr.keyframe.values == 1] - e0) / 1e6)
        i = np.searchsorted(kf, t, side="right") - 1
        inkf = (i >= 0) & (t - kf[np.clip(i, 0, None)] <= KF_TICKS * tick + 1e-9)
        kfv.append(x[inkf]); btv.append(x[~inkf])
    a = np.concatenate(kfv) if kfv else np.array([])
    b = np.concatenate(btv) if btv else np.array([])
    allx = np.concatenate([a, b])
    if not len(allx):
        return {}
    mu = allx.mean()
    tot = ((allx - mu) ** 2).sum()
    return {"n": len(allx), "mean": mu, "sigma": allx.std(), "kf_share_ticks": len(a) / len(allx),
            "kf_mean": a.mean() if len(a) else math.nan, "kf_sigma": a.std() if len(a) else math.nan,
            "bt_mean": b.mean() if len(b) else math.nan, "bt_sigma": b.std() if len(b) else math.nan,
            "kf_var_share": ((a - mu) ** 2).sum() / tot if tot else math.nan}


def noise() -> None:
    print("# Calm-time F1 noise: keyframe-linked peaks vs jitter between keyframes (option 0, read-only)\n")
    print(f"Calm ticks as stageb_compare f1 (unmasked, data, outside stimulus windows -1 / +3 s, after warm-up), video "
          f"clients (sub-ctrl excluded). Keyframe window = ticks within {KF_TICKS} ticks after a keyframe write of the same "
          "client (publishers/<sid>-frames.csv keyframe = 1, write_us). 'variance share' = the keyframe ticks' part of "
          "the total sum of squares about the pooled mean (sum over KF ticks of (x - mean)^2 / total). Sides: testbed (mvfst), "
          "TCP stand-in, QUIC default (bbr) and the BBR variants when present.\n")
    sides = [("testbed", None), ("TCP", TCPD), ("QUIC bbr", QD)]
    for v, lab in (("quic-b2-matched-bbr1", "QUIC bbr1"), ("quic-b2-matched-bbrH", "QUIC bbr:H")):
        if (HERE / "runs" / v).exists():
            sides.append((lab, HERE / "runs" / v))
    print("| cell | side | calm ticks | F1 mean / sigma | keyframe ticks share | keyframe ticks mean / sigma | between-keyframe mean / sigma | keyframe variance share |")
    print("|---|---|---|---|---|---|---|---|")
    pool = {lab: [] for lab, _ in sides}
    for n, tb, tc, q in cells():
        for lab, base in sides:
            rd = tb if base is None else base / n
            if not (rd / "sim" / "meta.json").exists() and base is not None:
                continue
            r = noise_side(rd)
            if not r:
                continue
            pool[lab].append(r)
            print(f"| {n.removeprefix('sim-B-')} | {lab} | {r['n']} | {f(r['mean'])} / {f(r['sigma'])} | {f(r['kf_share_ticks'])} | "
                  f"{f(r['kf_mean'])} / {f(r['kf_sigma'])} | {f(r['bt_mean'])} / {f(r['bt_sigma'])} | {f(r['kf_var_share'])} |")
    print("\n## Medians over the pairs\n")
    print("| side | pairs | F1 mean / sigma | keyframe ticks share | keyframe mean / sigma | between-keyframe mean / sigma | keyframe variance share |")
    print("|---|---|---|---|---|---|---|")
    for lab, L in pool.items():
        if not L:
            continue
        m = lambda k: f(np.median([r[k] for r in L if not math.isnan(r[k])]))  # noqa: E731
        print(f"| {lab} | {len(L)} | {m('mean')} / {m('sigma')} | {m('kf_share_ticks')} | {m('kf_mean')} / {m('kf_sigma')} | "
              f"{m('bt_mean')} / {m('bt_sigma')} | {m('kf_var_share')} |")


# ── 8. worked missed episodes (user 2026-11-21 item 5) ────────────────────

def episode_view(rd: Path, sid: str, a: float, b: float, missed_alarm=None) -> dict:
    import det_eval as d
    import frozen
    run = d.Run(rd)
    fz = frozen.fz
    fit = fz.FROZEN["OWD"]
    fz.s3.FLOORS.clear(); fz.s3.FLOORS.update(fit["floors"])
    fz.s3.FIXED_STATS.clear(); fz.s3.FIXED_STATS.update(fit["stats"])
    f_ = fz.tick_files(run, "OWD")[sid]
    df = fz.s3.load_flow(f_)
    r = fz.s3.run_cusum(df, fz.LABEL["v2"] + " +hold gate:level+cap", fit["g_ref"]["v2"], False)
    t = np.asarray(r["t"], float)
    w = (t >= a - 0.5) & (t <= min(b, a + d.SEARCH_S))
    pre = (t >= a - 5.0) & (t < a - 0.2) & ~df.masked.astype(bool).values[:len(t)] & ~df.no_data.astype(bool).values[:len(t)]
    sf = {k: np.asarray(v, float) for k, v in r["s_f"].items()}
    out = {"score_max": float(np.nanmax(np.asarray(r["score"], float)[w])) if w.any() else math.nan,
           "theta_on": fz.s3.THETA_ON,
           "G_max": float(np.nanmax(np.asarray(r["G"], float)[w])) if w.any() else math.nan,
           "signals_max": {k: float(np.nanmax(v[w])) if w.any() else math.nan for k, v in sf.items()},
           "signals_sum": {k: float(np.nansum(v[w])) for k, v in sf.items()},
           "F1_max_ms": float(np.nanmax(df.F1.values[:len(t)][w])) if w.any() else math.nan,
           "calm_F1_mean_5s": float(np.nanmean(df.F1.values[:len(t)][pre])) if pre.any() else math.nan,
           "calm_F1_sigma_5s": float(np.nanstd(df.F1.values[:len(t)][pre])) if pre.any() else math.nan,
           "loss_in_window": float(df.l.values[:len(t)][w].sum()), "sent_in_window": float(df.n.values[:len(t)][w].sum())}
    eps = frozen.episodes(rd).get(sid, [])
    lo, hi = a - d.PRE_ONSET_LEAD_S, min(b, a + d.SEARCH_S)
    out["alarm"] = next((x[0] for x in eps if lo <= x[0] <= hi), None)
    return out


def episode() -> None:
    import det_eval as d
    print("# Worked missed GT3 episodes, QUIC (matched ACK, bbr) vs the testbed, same cell, client and stimulus\n")
    print(f"Hit rule: an alarm start in [t_on - {d.PRE_ONSET_LEAD_S} s, min(t_end, t_on + {d.SEARCH_S} s)] (gt_score). Window "
          "for the detector values: [t_on - 0.5 s, min(t_end, t_on + SEARCH_S)]. Per-signal scores: the frozen v2-owd "
          "CUSUM's per-tick increments s_f (shadow_v2_step3.run_cusum, frozen OWD fit); score / G: its output and state. "
          "Calm baseline: F1 mean / sigma over [t_on - 5 s, t_on - 0.2 s], unmasked ticks.\n")
    picks = [("pfifo", "sim-B-A2-sburst-def-pfifo-r2"), ("PIE", "sim-B-A2-sburst-def-pie-r2"),
             ("CoDel", "sim-B-A4-hhier-def-codel-r1")]
    C = {n: (tb, tc, q) for n, tb, tc, q in cells()}
    for aqm, n in picks:
        tb, tc, q = C[n]
        gq = pd.read_csv(q / "truth" / "gt3.csv")
        gt = pd.read_csv(tb / "truth" / "gt3.csv")
        W = wins(tb)
        chosen = None
        for _, e in gq.iterrows():
            if e.t_on < d.WARMUP_S:
                continue
            v = episode_view(q, e.flow, float(e.t_on), float(e.t_end))
            if v["alarm"] is None:
                chosen = (e, v)
                break
        if not chosen:
            print(f"## {aqm}: {n}: no missed episode\n")
            continue
        e, v = chosen
        w = surge(W, float(e.t_on))
        cand = gt[(gt.flow == e.flow) & (gt.t_end >= (w["start"] if w else e.t_on - 1)) & (gt.t_on <= (w["end"] if w else e.t_end))]
        print(f"## {aqm}: {n}, client {e.flow}, stimulus {w['start']:.1f}-{w['end']:.1f} s (u {w.get('u')}, target {w.get('target')})\n" if w else f"## {aqm}: {n}, client {e.flow}\n")
        rows = [("QUIC (missed)", e, v)]
        if len(cand):
            et = cand.iloc[0]
            rows.append(("testbed", et, episode_view(tb, et.flow, float(et.t_on), float(et.t_end))))
        print("| side | GT3 episode s | peak / mean queue delay ms | loss rate | detected (alarm s) | score max (theta_on) | G max | per-signal max (sum) | F1 max ms | calm F1 mean / sigma before |")
        print("|---|---|---|---|---|---|---|---|---|---|")
        for lab, ee, vv in rows:
            sig = ", ".join(f"{k} {f(vv['signals_max'][k])} ({f(vv['signals_sum'][k], 1)})" for k in sorted(vv["signals_max"]))
            print(f"| {lab} | {ee.t_on:.2f}-{ee.t_end:.2f} | {f(ee.peak_q, 1)} / {f(ee.mean_q, 1)} | {f(ee.loss_rate, 3)} | "
                  f"{'no' if vv['alarm'] is None else f'yes ({vv['alarm']:.2f})'} | {f(vv['score_max'], 3)} ({vv['theta_on']}) | "
                  f"{f(vv['G_max'], 1)} | {sig} | {f(vv['F1_max_ms'], 1)} | {f(vv['calm_F1_mean_5s'])} / {f(vv['calm_F1_sigma_5s'])} |")
        if not len(cand):
            print(f"| testbed | no GT3 episode of {e.flow} in this stimulus | | | | | | | | |")
        print()


# ── 9. BBR variant comparison (user 2026-11-21) ───────────────────────────

SIX = ["sim-B-A2-sburst-def-pfifo-r1", "sim-B-A2-sburst-def-pfifo-r2", "sim-B-A2-sburst-def-pie-r1",
       "sim-B-A2-sburst-def-pie-r2", "sim-B-A4-hhier-def-pfifo-r1", "sim-B-A1-calm-base-pfifo-r1"]


def phase_stats(rd: Path) -> dict:
    """Shared video clients: entries into startup after leaving it (per client), share of calm time per phase."""
    import det_eval as d
    import stageb_compare as c
    run = d.Run(rd)
    W = c.windows(rd)
    re, tot = [], {}
    for s in run.subs:
        if s == c.CTRL:
            continue
        a = pd.read_csv(run.sender_file(s, "acks"), usecols=["mono_us", "phase"])
        t = run.t_mono_us(a.mono_us.values)
        ph = a.phase.values
        seg = ph[np.r_[0, np.flatnonzero(ph[1:] != ph[:-1]) + 1]]
        left = False
        n = 0
        for p in seg:
            if p != "startup":
                left = True
            elif left:
                n += 1
        re.append(n)
        dt = np.diff(t, append=t[-1])
        m = c.calm_mask(t, W, run.duration)
        for p in np.unique(ph):
            tot[p] = tot.get(p, 0.0) + float(dt[m & (ph == p)].sum())
    T = sum(tot.values()) or 1.0
    return {"reentries_median": float(np.median(re)) if re else math.nan, "reentries_max": max(re) if re else 0,
            "calm_share": {k: v / T for k, v in tot.items()}}


def retx_share(rd: Path, W) -> float:
    pub = next((rd / "publishers").iterdir())
    rx = sent = 0.0
    for f in pub.glob("*-cc.csv"):
        sid = f.name.removesuffix("-cc.csv")
        for w in W:
            x = cc_delta(rd, sid, w["start"], w["end"], ["retx_bytes", "bytes_sent"])
            rx += x["retx_bytes"]; sent += x["bytes_sent"]
    return rx / sent if sent else math.nan


def variants() -> None:
    global SIX
    if __import__("os").environ.get("ALL_CELLS"):   # all 22 B2 cells (bbr1 Q2-Q7, user 2026-11-21)
        SIX = [n for n, *_ in cells()]
    import health_lite as hl
    import stageb_compare as c
    rows = {"testbed": {}, "TCP": {}}
    for r in map(json.loads, (QUICLAB / "reports" / "sim-stageB2-streams" / "rows-matched.jsonl").read_text().splitlines()):
        rows["testbed"][r["name"]] = r["testbed"]; rows["TCP"][r["name"]] = r["sim"]
    src = {"QUIC bbr": ("rows-matched.jsonl", QD), "QUIC bbr1": ("rows-matched-bbr1.jsonl", HERE / "runs" / "quic-b2-matched-bbr1"),
           "QUIC bbr:H": ("rows-matched-bbrH.jsonl", HERE / "runs" / "quic-b2-matched-bbrH")}
    dirs = {"testbed": None, "TCP": TCPD}
    for lab, (fn, d_) in src.items():
        p = QUICLAB / "reports" / "sim-quic" / "b2" / fn
        rows[lab] = {r["name"]: r["sim"] for r in map(json.loads, p.read_text().splitlines()) if "sim" in r} if p.exists() else {}
        dirs[lab] = paths.resolve(d_)
    sides = list(rows)
    C = {n: tb for n, tb, _, _ in cells()}
    print("# BBR variant comparison on 6 B2 cells: testbed (mvfst BBRv1) vs TCP stand-in vs QUIC bbr (BBRv3, default) / bbr1 (BBRv1) / bbr:H (BBRv3, PTO startup re-entry off)\n")
    print("All QUIC sides --qack matched (recorded ACK patch matched to the testbed). FLAG: picoquic's BBR is not mvfst's BBR "
          "(bbr1 included: picoquic's BBRv1, differences in the report). Numbers and gaps, no verdict.\n")
    print("## 1. BBR phases (shared clients): entries into startup after leaving it per client (median / max), share of calm time per phase\n")
    print("| cell | " + " | ".join(sides) + " |\n|---|" + "---|" * len(sides))
    for n in SIX:
        cellv = []
        for lab in sides:
            rd = C[n] if lab == "testbed" else dirs[lab] / n
            if lab != "testbed" and not (rd / "sim" / "meta.json").exists():
                cellv.append("-"); continue
            ps = phase_stats(rd)
            sh = ps["calm_share"]
            cellv.append(f"{f(ps['reentries_median'], 0)} / {ps['reentries_max']}; " + ", ".join(f"{k} {v:.2f}" for k, v in sorted(sh.items()) if v >= 0.005))
        print(f"| {n.removeprefix('sim-B-')} | " + " | ".join(cellv) + " |")
    keys = [("f1_mean", "calm F1 mean"), ("f1_sigma", "calm F1 sigma"), ("v2_r", "GT3 recall (v2-owd)"), ("v2_p", "GT3 precision"),
            ("v2_delay_p50_ms", "detection delay p50 ms"), ("spread_p50_ms", "onset spread p50 ms"), ("spread_p90_ms", "onset spread p90 ms"),
            ("d1bw_delay_p50_ms", "D1-bw reaction p50 ms"), ("q_peak_p50_ms", "keyframe queue peak p50 ms"), ("rate_in_stimulus", "video rate in stimulus / nominal")]
    print("\n## 2. Detector and Q5 rows per cell (value; agreement with the testbed by stageb_compare.LIMITS where a limit exists)\n")
    for k, lab_k in keys:
        print(f"\n### {lab_k} ({k})\n\n| cell | " + " | ".join(sides) + " |\n|---|" + "---|" * len(sides))
        okc = {lab: [0, 0] for lab in sides}
        for n in SIX:
            tbv = rows["testbed"].get(n, {}).get(k, math.nan)
            out = []
            for lab in sides:
                v = rows[lab].get(n, {}).get(k, math.nan)
                v = math.nan if v is None else v
                ver = c.agree(k, tbv, v) if (k in c.LIMITS and lab != "testbed") else ""
                if ver in ("ok", "FAIL"):
                    okc[lab][1] += 1; okc[lab][0] += ver == "ok"
                out.append(f"{f(v, 3)}" + (f" {ver}" if ver else ""))
            print(f"| {n.removeprefix('sim-B-')} | " + " | ".join(out) + " |")
        if k in c.LIMITS:
            print("| **within limit** | - | " + " | ".join(f"{okc[l][0]} / {okc[l][1]}" for l in sides[1:]) + " |")
    print("\n## 3. SETS (k = 2: leaf F1 / pair P / pair R)\n\n| cell | " + " | ".join(sides) + " |\n|---|" + "---|" * len(sides))
    from qcompare import sets_row
    for n in SIX[:-1]:
        print(f"| {n.removeprefix('sim-B-')} | " + " | ".join(" / ".join(f(x, 2) for x in sets_row(rows[lab].get(n, {}).get("sets"), "k2")) for lab in sides) + " |")
    print("\n## 4. Receive stalls (gaps >= 2 s; longest gap per client p50 / max; cell's longest gap closes past surge end)\n")
    print("| cell | " + " | ".join(sides) + " |\n|---|" + "---|" * len(sides))
    for n in SIX:
        W = wins(C[n])
        out = []
        for lab in sides:
            rd = C[n] if lab == "testbed" else dirs[lab] / n
            if lab != "testbed" and not (rd / "sim" / "meta.json").exists():
                out.append("-"); continue
            st = stall_stats(rd, W)
            L = np.array(st["longest"])
            out.append(f"{st['n2']} in {st['clients2']}; {f(np.median(L))} / {f(L.max())} s; {f(st['max_past']) if st['max'] and st['max'] >= 2 else '(<2 s)'}")
        print(f"| {n.removeprefix('sim-B-')} | " + " | ".join(out) + " |")
    print("\n## 5. Retransmitted share of sent bytes in stimulus windows (cc.csv) and health-lite item 8 (offered / planned, min-max)\n")
    print("| cell | " + " | ".join(sides) + " |\n|---|" + "---|" * len(sides))
    for n in SIX[:-1]:
        W = wins(C[n])
        out = []
        for lab in sides:
            rd = C[n] if lab == "testbed" else dirs[lab] / n
            if lab != "testbed" and not (rd / "sim" / "meta.json").exists():
                out.append("-"); continue
            rs = retx_share(rd, W)
            i8 = "" if lab == "testbed" else (lambda h: f"; item 8 {f(h.get('ratio_min'), 3)}-{f(h.get('ratio_max'), 3)}")(hl.item_stimulus_load(rd))
            out.append(f"retx {f(100 * rs, 1)} %{i8}")
        print(f"| {n.removeprefix('sim-B-')} | " + " | ".join(out) + " |")


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "q7":
        q7(Path(sys.argv[2]))
    else:
        {"stalls": stalls, "phase": phase, "causes": causes, "retx": retx, "q6": q6, "noise": noise, "episode": episode, "variants": variants}[cmd]()

#!/usr/bin/env python3
"""K5 report (user order 2026-11-21, item 1). Rows: ref/rows.jsonl (K1 A2 / A4 BBR, K3 C1 Copa at 1000 ms, adaptation
off), k5/rows.jsonl, k5rerun/rows.jsonl (main rows of their three cells; the originals are left out of every table
here and listed as flagged). Sender / client logs read directly for the rate and frame columns (read-only).

    k5_report.py   -> report.md, figure.csv

Detector table (roles of the ground-truth spec): precision = matched alarm starts / alarm starts against GT-Q (flows
except sub-ctrl); headline recall = alarm on at the GT-H (600 ms) harm onset; delay from the GT-Q onset = L_obs (from
the observable onset t_obs) and L_0 (from the queue onset t0), p50 / p90 over detected episodes, with the share of GT-Q
episodes not detected (censored); GT-L side column: onset recall (2 s rule) next to alarm-on recall; false alarms per
flow-hour against GT-Q.
Contribution (R2 code, frozen detector, per alarm): (1) R2 normalisation, each signal's signed tick sum since the last
G = 0 divided by G at the alarm (sums to 1); (2) positives only, each signal's positive sum / the sum of all positive
sums. Mean over alarms. F1 = RTT above its running minimum (level), F2 = change of F1 over 2 ticks (slope),
F3 = growth of the sender backlog (inflight + stream buffer) over 30 ticks per delivered rate (slope; the sender-
backlog signal), loss = loss-count likelihood ratio (level, gated by a positive F2 / F3 in the last 3 ticks)
(scripts/shadow_v2_step1.py:124-142, shadow_v2_step3.py:13-15).
Rate reductions, per alarm of a video client: adaptation = time from the alarm start to the first adapt.csv row whose
scale is below the scale in force at the alarm start (user decision); congestion controller = the same rule on the
controller's rate (BBR bw_est_bps, Copa pacing_bps, cc.csv) (the adaptation rule applied to the controller's rate).
"No reduction" = none before that alarm episode ends (no other cut-off). Frames over budget = frames sent (publisher
frames.csv) whose client late_us > 0 (missed the 600 ms playout) or never received, over the frames sent; frames
dropped at the sender are not in it and are given apart as the dropped bytes share; in stimulus windows and over the run. Recovery (adaptation on): per stimulus window, time from
the window end to the first adapt row whose scale is back at or above the scale in force at the window start.
"""
from __future__ import annotations

import csv
import json
import math
import re
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
import sys  # noqa: E402
sys.path.insert(0, str(ROOT / "scripts"))
import det_eval as d  # noqa: E402

CTRL = "sub-ctrl"
FEATS = ("F1", "F2", "F3", "loss")
RERUN = {"v4-G1-hhier-bbr-b1000-on-red-r2", "v4-G1-hhier-copa-b1000-on-red-r2", "v4-G2-hhier-copa-b1000-off-red-r2"}
# footnotes (user 2026-11-21: mark in the tables with the reason, no re-run)
FOOT_CELL = {"v4-G1-hhier-bbr-b1000-on-red": "a", "v4-G1-hhier-copa-b1000-on-red": "b", "v4-G2-hhier-copa-b1000-off-red": "c"}
FOOT_GROUP = {("hhier", "bbr", 1000, True): "a", ("hhier", "copa", 1000, True): "b", ("hhier", "copa", 1000, False): "c"}
FOOTNOTES = ("Footnotes (user 2026-11-21: marked, no re-run): (a) v4-G1-hhier-bbr-b1000-on-red-r2: the original "
             "overlapped analysis batches (check B: CPU idle p50 0.140 below the clean cell value); its re-run is the row "
             "used. (b) v4-G1-hhier-copa-b1000-on-red-r1: overlapped the A.4 batch (check B: CPU idle p50 0.124 below "
             "the clean cell value); kept, flagged. (c) v4-G2-hhier-copa-b1000-off-red: the original r2 and its re-run "
             "differ beyond the seed yardstick (check A: delay p90 +116 ms, on at harm 0.944 vs 1.000, SETS events +7) "
             "with only 2.5 min of overlap, so the overlap does not explain it; the re-run is the row used.\n")


# How the K5 sender sets its rate and drops frames (user 2026-11-21: stated at the top of the report).
SENDER_RULE = "## Sender rule in K5 (from the code: qvideo/src/Adapt.h, Server.cpp, SendQueue.h; scripts/k5_suite.py)\n\n- Adaptation on (adapt_x = 0.85, adapt_floor = 0.3; scripts/k5_suite.py:41, 61-66): every 50 ms (publisher stats tick, stats_ms = 50) the sender reads the controller's estimate E and sets scale = clamp(0.85 * E / nominal, 0.3, 1) (Adapt.h:31-38, Server.cpp:717-724). Every frame produced after that is its nominal size times scale (at least the frame header) (Adapt.h:40-45, Server.cpp:610-612). So video rate = min(nominal, max(0.3 * nominal, 0.85 * E)): it is never above the nominal rate and never below 30 % of it. Frames already in the send queue keep their size. If there is no estimate yet (E <= 0), the scale stays as it was; it starts at 1.\n- E for BBR (mvfst BBR v1) is its bandwidth estimate: the maximum delivery-rate sample over 10 round trips (Server.cpp:701-703, Adapt.h:16-19; mvfst Bbr.h:29+41, BbrBandwidthSampler.cpp:20-21). E for Copa is cwnd * 8 / srtt (Adapt.h:20). Copa reports no bandwidth estimate.\n- Recovery: there is no separate recovery rule (Adapt.h:7). The scale is recomputed from the current E every 50 ms, so the rate rises as soon as E rises. BBR: a sample from an application-limited packet enters the max filter only if it is at least the current maximum (BbrBandwidthSampler.cpp:164-176). A flow held below its own estimate therefore does not pull E down to its own sending rate; E falls only through samples sent while not application-limited. Copa in mvfst has no application-limited handling (Copa.cpp:436-442): cwnd / srtt comes from every ACK, so it gets no such protection.\n- Drops (send-queue limit L = send_buffer_ms: 600, 1000 or 3000 ms, or 0): frames wait in a sender queue and are passed to QUIC only while QUIC's unsent bytes are below one cwnd (Server.cpp:619-641). Every 5 ms, and on every frame tick, the head frame is checked (Server.cpp:121, 554-561, 627). If it is older than L (L = 3000: more than 3 s since it was produced), its whole GOP is dropped. That means the GOP's queued frames and the frames of that GOP not yet produced. Sending starts again at the next keyframe (SendQueue.h:18-47). A frame already passed to QUIC is never dropped. With L = 0 there is no queue in front of QUIC: every frame is written to QUIC at once and nothing is dropped (Server.cpp:631-632, SendQueue.h:38). The same drop rule applies whether adaptation is on or off.\n- Non-adaptive K5 modes (adapt_x = 0, the default): the server gets no --adapt_* flags (quiclab/orchestrator/mininet_backend.py:557-559). Frames keep their nominal sizes (Adapt.h:41-43), no adapt.csv is written, and only the send-queue limit acts. K5 cells: off with L = 600, 3000 or 0 (S1), 1000 (S2, G2, references) and 3000 (G3); on with L = 1000 or 3000 (A1, P1) and 1000 (G1) (k5_suite.py:74-85)."

def load(p):
    return [json.loads(x) for x in Path(p).read_text().splitlines() if x.strip()] if Path(p).exists() else []


def cell_key(r):
    n = r["run"]
    m = re.match(r"v4-(\w+)-(\w+)-(bbr|copa)-b(\d+)-(on|off)-(\w+)-r(\d+)", n)
    if m:
        blk, typ, cc, b, on, aqm, rep = m.groups()
        return {"block": blk, "type": typ, "cc": cc, "buf": int(b), "adapt": on == "on", "aqm": aqm, "rep": int(rep)}
    m = re.match(r"v4-(\w+)-(\w+)-(def|copa)-(\w+)-r(\d+)", n)
    blk, typ, v, aqm, rep = m.groups()
    return {"block": blk, "type": typ, "cc": "copa" if v == "copa" else "bbr", "buf": 1000, "adapt": False, "aqm": aqm,
            "rep": int(rep)}


def det_metrics(rows):
    qa = qm = fp = 0
    fh = 0.0
    hon = hn = 0
    lobs, l0 = [], []
    eps = cens = 0
    gep = gdet = gaon = 0
    for r in rows:
        for x in r.get("gtq") or []:
            if x["detector"] == "v2-owd" and x["flow"] != CTRL:
                qa += x["alarms"]
                qm += x["alarms_matched"]
                fp += x["fp"]
                fh += x["flow_hours"]
        h = (r.get("harm") or {}).get("v2-owd", [0, 0])
        hon += h[0]
        hn += h[1]
        for e in r.get("gtq_eps") or []:
            if e["flow"] == CTRL:
                continue
            eps += 1
            if e["hit"]:
                if e["L_obs_ms"] is not None and math.isfinite(e["L_obs_ms"]):
                    lobs.append(e["L_obs_ms"])
                l0.append(e["L_0_ms"])
            else:
                cens += 1
        g = r["score_v2"]["GT3"]["v2-owd"]
        gep += g["episodes"]
        gdet += g["detected"]
        gaon += g.get("alarm_on", 0)
    pct = lambda a, q: float(np.percentile(a, q)) if a else math.nan  # noqa: E731
    return {"P": qm / qa if qa else math.nan, "HARM": hon / hn if hn else math.nan, "hn": hn,
            "Lobs50": pct(lobs, 50), "Lobs90": pct(lobs, 90), "L050": pct(l0, 50), "L090": pct(l0, 90),
            "cens": cens / eps if eps else math.nan, "eps": eps, "GR": gdet / gep if gep else math.nan,
            "GAON": gaon / gep if gep else math.nan, "FA": fp / fh if fh else math.nan}


def contrib(rows):
    a = {f: [] for f in FEATS}
    b = {f: [] for f in FEATS}
    n = 0
    for r in rows:
        for s, c in (r.get("contrib") or {}).items():
            for al in c.get("alarms", []):
                n += 1
                for f in FEATS:
                    if al.get(f) is not None:
                        a[f].append(al[f])
        for s, L in (r.get("signed") or {}).items():
            for al in L:
                tot = sum(max(0.0, al["pos"].get(f, 0.0)) for f in FEATS)
                if tot > 0:
                    for f in FEATS:
                        b[f].append(al["pos"].get(f, 0.0) / tot)
    return {f: (float(np.mean(a[f])) if a[f] else math.nan) for f in FEATS}, \
        {f: (float(np.mean(b[f])) if b[f] else math.nan) for f in FEATS}, n


def rd_of(r):
    for c in ("2026-11-19_2213_v4-K5", "2026-11-20_2211_v4-K5-rerun", "2026-11-16_0105_v4-K1",
              "2026-11-16_0105_v4-K3"):
        if r.get("campaign") == c:
            return ROOT / ".runs" / c / r["run"]
    return None


def first_below(ts, vs, t_start, t_end):
    """time from t_start to the first sample after it below the value in force at t_start; None if none before t_end"""
    i = int(np.searchsorted(ts, t_start, side="right")) - 1
    if i < 0:
        return None
    v0 = vs[i]
    j = i + 1
    while j < len(ts) and ts[j] <= t_end:
        if vs[j] < v0:
            return ts[j] - t_start
        j += 1
    return None


def sender_metrics(r):
    rd = rd_of(r)
    run = d.Run(rd)
    stim = [(float(x["start"]), float(x["end"])) for x in csv.DictReader(open(rd / "v3-stimuli.csv"))]
    out = {"adapt_red": [], "adapt_none": 0, "cc_red": [], "cc_none": 0, "alarms": 0, "alarm_dur": [],
           "frames": 0, "over": 0, "frames_stim": 0, "over_stim": 0, "drop_bytes": 0, "prod_bytes": 0,
           "recovery": [], "recovery_none": 0}
    insw = lambda t: any(a <= t < b for a, b in stim)  # noqa: E731
    for s, sp in (r.get("alarm_spans") or {}).items():
        if s == CTRL:
            continue
        pub = rd / "publishers" / "pub"
        cc = list(csv.DictReader(open(pub / f"{s}-cc.csv"))) if (pub / f"{s}-cc.csv").exists() else []
        if cc:
            ct = np.array([run.t_unix_us(float(x["t_us"])) for x in cc])
            col = "bw_est_bps" if cc[0]["cc"] == "bbr" else "pacing_bps"
            cv = np.array([float(x[col] or 0) for x in cc])
        ad = (r.get("sender") or {}).get(s, {}).get("adapt")
        for a, b in sp:
            if a < d.WARMUP_S:
                continue
            out["alarms"] += 1
            out["alarm_dur"].append(b - a)
            if ad:
                x = first_below(np.array(ad["t"]), np.array(ad["scale"]), a, b)
                (out["adapt_red"].append(x) if x is not None else None)
                out["adapt_none"] += x is None
            if cc:
                x = first_below(ct, cv, a, b)
                (out["cc_red"].append(x) if x is not None else None)
                out["cc_none"] += x is None
        if ad:
            at, sc = np.array(ad["t"]), np.array(ad["scale"])
            for a, b in stim:
                i = int(np.searchsorted(at, a, side="right")) - 1
                if i < 0:
                    continue
                v0 = sc[i]
                k = int(np.searchsorted(at, b, side="left"))
                hit = next((at[j] - b for j in range(k, len(at)) if sc[j] >= v0 - 1e-9), None)
                (out["recovery"].append(hit) if hit is not None else None)
                out["recovery_none"] += hit is None
        sd = (r.get("sender") or {}).get(s, {})
        out["drop_bytes"] += sd.get("drop_bytes", 0)
        out["prod_bytes"] += sd.get("prod_bytes", 0)
        pf, cf = pub / f"{s}-frames.csv", rd / "clients" / f"{s}-frames.csv"
        if pf.exists() and cf.exists():
            late = {x["index"]: int(x["late_us"]) for x in csv.DictReader(open(cf))}
            dr_n = len(sd.get("drops", []))  # GOP-level drop events (not frames)
            for x in csv.DictReader(open(pf)):
                t = run.t_unix_us(float(x["send_us"]))
                if t < d.WARMUP_S:
                    continue
                miss = late.get(x["index"], 1) > 0
                out["frames"] += 1
                out["over"] += miss
                if insw(t):
                    out["frames_stim"] += 1
                    out["over_stim"] += miss
            del dr_n
    return out


def f(v, dd=3):
    return "-" if v is None or (isinstance(v, float) and not math.isfinite(v)) else f"{v:.{dd}f}"


def q(a, dd=0):
    return "-" if not a else f"{np.percentile(a, 50) * (1e3 if dd == 'ms' else 1):.0f} / " \
        f"{np.percentile(a, 90) * (1e3 if dd == 'ms' else 1):.0f}"


def main():
    ref = load(HERE / "ref" / "rows.jsonl")
    k5 = load(HERE / "k5" / "rows.jsonl")
    rr = load(HERE / "k5rerun" / "rows.jsonl")
    err = [r for r in ref + k5 + rr if "error" in r]
    k5 = [r for r in k5 if "error" not in r and r["run"] not in RERUN] + [r for r in rr if "error" not in r]
    ref = [r for r in ref if "error" not in r]
    for r in k5 + ref:
        r["_k"] = cell_key(r)
    dis = {}
    for x in (ROOT / "reports" / "disconnect-2026-11-20" / "rows.jsonl").read_text().splitlines():
        j = json.loads(x)
        dis[j["run"]] = j
    lost = sorted(r["run"] for r in k5 + ref if dis.get(r["run"], {}).get("early"))
    L = ["# K5: sender policy, adaptation and per-signal contribution (2026-11-21; frozen detector v2-owd; R2 code)\n",
         SENDER_RULE + "\n",
         f"Client disconnects (standing rule): {len(lost)} of {len(k5) + len(ref)} runs had a client whose connection "
         f"ended early{': ' + ', '.join(lost) if lost else ''}.\n",
         f"Few-runs notice: K5 cells have 2 seeds; the reference cells 5 (K1 A2 / A4) or 2 (K3 C1). Errors: {len(err)}."
         " The three K5 re-runs replace their originals (flagged originals: " + ", ".join(sorted(RERUN)) + ").\n",
         __doc__.split("\n\n", 2)[2].strip().replace("\n", " ") + "\n"]
    # ---- 1. send-queue limit x CC x AQM (S-BURST, adaptation off): contribution + detector
    L.append("## 1. Send-queue limit (S-BURST, adaptation off): contribution and detector, BBR and Copa apart\n")
    L.append("Send-queue limit: 0 = unlimited (K5 S1 b0), 600 / 3000 ms (K5 S1), 1000 ms = reference (K1 A2 BBR, K3 C1 "
             "Copa). Contribution: R2 normalisation | positives only.\n")
    L.append("| CC | AQM | queue limit | runs | alarms | F1 | F2 | F3 (backlog) | loss | F1+ | F2+ | F3+ | loss+ | precision "
             "(GT-Q) | on at harm | L_obs p50 / p90 ms | L_0 p50 / p90 ms | not detected | GT-L onset / alarm-on R | FA / flow-h |")
    L.append("|---" * 20 + "|")
    fig = []
    sb = [r for r in k5 + ref if r["_k"]["type"] == "sburst" and not r["_k"]["adapt"] and r["_k"]["block"] in ("S1", "A2", "C1")]
    for cc in ("bbr", "copa"):
        for aqm in ("pfifo", "codel", "pie", "red"):
            for buf in (600, 1000, 3000, 0):
                X = [r for r in sb if r["_k"]["cc"] == cc and r["_k"]["aqm"] == aqm and r["_k"]["buf"] == buf]
                if not X:
                    continue
                c1, c2, na = contrib(X)
                m = det_metrics(X)
                fig.append({"cc": cc, "aqm": aqm, "buf": buf, **{f"r2_{k}": v for k, v in c1.items()},
                            **{f"pos_{k}": v for k, v in c2.items()}})
                L.append(f"| {cc} | {aqm} | {'unlimited' if buf == 0 else buf} | {len(X)} | {na} | "
                         + " | ".join(f(c1[x]) for x in FEATS) + " | " + " | ".join(f(c2[x]) for x in FEATS)
                         + f" | {f(m['P'])} | {f(m['HARM'])} | {f(m['Lobs50'], 0)} / {f(m['Lobs90'], 0)} | "
                         f"{f(m['L050'], 0)} / {f(m['L090'], 0)} | {f(m['cens'])} | {f(m['GR'])} / {f(m['GAON'])} | "
                         f"{f(m['FA'], 2)} |")
    L.append("")
    # F3 vs queue limit summary
    L.append("F3 (sender backlog) share by queue limit, pooled over AQMs (R2 normalisation | positives only):\n")
    L.append("| CC | 600 ms | 1000 ms (ref) | 3000 ms | unlimited |")
    L.append("|---|---|---|---|---|")
    for cc in ("bbr", "copa"):
        cells = []
        for buf in (600, 1000, 3000, 0):
            X = [r for r in sb if r["_k"]["cc"] == cc and r["_k"]["buf"] == buf]
            c1, c2, na = contrib(X) if X else ({"F3": math.nan}, {"F3": math.nan}, 0)
            cells.append(f"{f(c1['F3'])} | {f(c2['F3'])} ({len(X)} runs)" if X else "-")
        L.append(f"| {cc} | " + " | ".join(cells) + " |")
    L.append("")
    # ---- 2. adaptation on vs off
    L.append("## 2. Adaptation (A1 S-BURST on, G1 H-HIERL on) next to the same cells off\n")
    L.append("Off counterparts: S-BURST 1000 ms = K1 A2 (BBR) / K3 C1 (Copa); S-BURST 3000 ms = K5 S1 b3000; H-HIERL "
             "1000 ms = K5 G2 / K1 A4 (BBR) / K3 C1 hhier (Copa); P1 on / off in K5. Times in ms (p50 / p90).\n")
    L.append("| block | CC | queue limit | adaptation | runs | alarms | alarm duration s p50 / p90 | adaptation: alarm -> "
             "first reduction ms | no reduction | CC: alarm -> first reduction ms | no reduction | frames over budget "
             "(stimulus / run) | sender drops (bytes share) | recovery after stimulus ms | no recovery | on at harm | "
             "precision (GT-Q) |")
    L.append("|---" * 17 + "|")
    groups = defaultdict(list)
    for r in k5 + ref:
        k = r["_k"]
        if k["block"] in ("A1", "G1", "G2", "G3", "P1", "S1", "A2", "A4", "C1") and k["type"] in ("sburst", "hhier",
                                                                                                    "spersist"):
            if k["block"] == "S1" and k["buf"] != 3000:
                continue
            groups[(k["type"], k["cc"], k["buf"], k["adapt"])].append(r)
    for key in sorted(groups):
        X = groups[key]
        S = [sender_metrics(r) for r in X]
        agg = defaultdict(list)
        for s in S:
            for kk, v in s.items():
                (agg[kk].extend(v) if isinstance(v, list) else agg[kk].append(v))
        m = det_metrics(X)
        tot = lambda kk: sum(agg[kk])  # noqa: E731
        L.append(f"| {key[0]} | {key[1]} | {key[2]} | {'on' if key[3] else 'off'} | {len(X)} | {tot('alarms')} | "
                 f"{f(np.percentile(agg['alarm_dur'], 50), 1) if agg['alarm_dur'] else '-'} / "
                 f"{f(np.percentile(agg['alarm_dur'], 90), 1) if agg['alarm_dur'] else '-'} | "
                 f"{q(agg['adapt_red'], 'ms')} | {tot('adapt_none') if key[3] else '-'} | {q(agg['cc_red'], 'ms')} | "
                 f"{tot('cc_none')} | {f(tot('over_stim') / tot('frames_stim')) if tot('frames_stim') else '-'} / "
                 f"{f(tot('over') / tot('frames')) if tot('frames') else '-'} | "
                 f"{f(tot('drop_bytes') / tot('prod_bytes')) if tot('prod_bytes') else '-'} | "
                 f"{q(agg['recovery'], 'ms') if key[3] else '-'} | {tot('recovery_none') if key[3] else '-'} | "
                 f"{f(m['HARM'])} | {f(m['P'])} |" + (f" ({FOOT_GROUP[key]})" if key in FOOT_GROUP else ""))
    L.append("")
    L.append(FOOTNOTES)
    # ---- 3. per cell detector table (5a-style, roles)
    L.append("## 3. Detector per K5 cell (roles of the ground-truth spec; seeds pooled, per-seed in figure.csv)\n")
    L.append("| cell | runs | precision (GT-Q) | on at harm (n) | L_obs p50 / p90 ms | L_0 p50 / p90 ms | not detected | GT-L "
             "onset R / alarm-on R | FA / flow-h |")
    L.append("|---" * 9 + "|")
    cells = defaultdict(list)
    for r in k5:
        cells[r["run"].rsplit("-r", 1)[0]].append(r)
    for c, X in sorted(cells.items()):
        m = det_metrics(X)
        L.append(f"| {c}{' (' + FOOT_CELL[c] + ')' if c in FOOT_CELL else ''} | {len(X)} | {f(m['P'])} | {f(m['HARM'])} ({m['hn']}) | {f(m['Lobs50'], 0)} / {f(m['Lobs90'], 0)}"
                 f" | {f(m['L050'], 0)} / {f(m['L090'], 0)} | {f(m['cens'])} | {f(m['GR'])} / {f(m['GAON'])} | "
                 f"{f(m['FA'], 2)} |")
    L.append("")
    L.append(FOOTNOTES)
    (HERE / "report.md").write_text("\n".join(L) + "\n")
    with open(HERE / "figure.csv", "w", newline="") as fh:
        if fig:
            w = csv.DictWriter(fh, fieldnames=list(fig[0]))
            w.writeheader()
            w.writerows(fig)
    print("\n".join(L[:40]))


if __name__ == "__main__":
    main()

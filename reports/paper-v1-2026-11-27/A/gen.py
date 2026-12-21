#!/usr/bin/env python3
"""Writes ../A-k6.md from a.json (a.py)."""
import json
from pathlib import Path
H = Path(__file__).resolve().parent
J = json.load(open(H / 'a.json')); A = J['A1']
ORDER = ("GATE", "E1", "E3", "E2", "E4"); CH = ("1_load_share", "2_ecn", "3_mtu", "4_health", "5_surge", "6_phase")
L = ["# Part A: K6 report (note 2026-11-27 12:00)", "",
     "Campaign `.runs/2026-11-27_0036_v4-K6` (2026-11-27 00:36-11:30), 76 runs. All values measured (M) from stored check files, sender / client logs and router traces; read-only; no detector scoring. Code: `A/a.py`, `A/gen.py`, `../paper-v1-2026-11-26/K6/after.py`.", "",
     "## A1. Health, failed checks, client disconnects per block", "",
     "| block | runs | checks 1-6 (ok / FAIL / not applicable) | v4 path / pause / salvo failed | GT1-3 written | clients | disconnected | clients with a recovered stall (>= 2 s) / gaps | longest receive gap s |",
     "|---|---|---|---|---|---|---|---|---|"]
for b in ORDER:
    rs = [r for r in A if r['block'] == b]
    tot = [0, 0, 0]
    for r in rs:
        for k in CH:
            v = r['checks'][k]; tot[0] += v is True; tot[1] += v is False; tot[2] += v is None
    cs = [c for r in rs for c in r['clients']]
    L.append(f"| {b} | {len(rs)} | {tot[0]} / {tot[1]} / {tot[2]} | {sum(any(v is False for v in r['v4'].values()) for r in rs)} | {sum(len(r['truth']) == 3 for r in rs)} / {len(rs)} | {len(cs)} | {sum(c['disconnected'] for c in cs)} | {sum(bool(c['gaps']) for c in cs)} / {sum(len(c['gaps']) for c in cs)} | {max(c['longest_gap_s'] for c in cs):.2f} |")
L += ["", "- Runs that failed a check: **none**. Not applicable: 5_surge on the 10 gate runs (calm, no stimulus).",
      "- Disconnect rule (as the simulation report): last complete frame > 2 s before the end, no frame, or an abnormal stop reason in the client log. Reported, never a gate. Per-client stall list: `../paper-v1-2026-11-26/K6/AFTER.md`.", ""]
L += ["## A2. E4 chain: queue per hop, health-check targets", "",
      "Packet sojourn (router trace, dequeues) inside the stimulus windows (+2 s) and in calm time. Only the bottleneck hop is shaped; the two other hops are unshaped (user 2026-11-27).", "",
      "| run | bottleneck hop | bottleneck sojourn in surges p50 / max ms | other hops: max sojourn in surges / calm ms | health-check targets (v4 rule) | special marking in plan |", "|---|---|---|---|---|---|"]
mx = 0
for r in J['A2']:
    m = [h for h in r['hops'].values() if h['shaped']][0]; o = [h for h in r['hops'].values() if not h['shaped']]
    om = max(h['surge_max'] for h in o); oc = max(h['calm_max'] for h in o); mx = max(mx, om, oc)
    L.append(f"| {r['run']} | {m['hop']} | {m['surge_p50']:.1f} / {m['surge_max']:.1f} | {om:.2f} / {oc:.2f} | {', '.join(r['targets'])} | {'yes' if r['bottleneck_flag_in_plan'] else 'none'} |")
L += ["", f"- In all 18 runs only the bottleneck hop queues; the unshaped hops never exceed {mx:.2f} ms of sojourn. Health checks ran with the v4 rule (targets = shaped egresses = the bottleneck only); no special marking is in place (it was reverted before the campaign).", ""]
L += ["## A3. GOP length in the sender log", "",
      "Keyframe steps = differences of the frame index between consecutive keyframes in `publishers/pub/<client>-frames.csv`; a step of 2 or more GOPs means the sender dropped whole GOPs (GOP-aware head drop at the 1000 ms sender queue).", "",
      "| run | planned GOP ms | GOP in frames | keyframe steps seen (frames) | all steps whole GOPs | smallest step = 1 GOP | keyframe spacing ms (median) |", "|---|---|---|---|---|---|---|"]
okc = 0
for r in J['A3']:
    gf = r['gop_ms_planned'] * 30 // 1000
    fr = sorted({f for v in r['clients'].values() for f in v[0]})
    whole = all(f % gf == 0 for f in fr); one = fr[0] == gf
    okc += whole and one
    sp = sorted(v[1] for v in r['clients'].values()); med = sp[len(sp) // 2]
    L.append(f"| {r['run']} | {r['gop_ms_planned']} | {gf} | {fr} | {'yes' if whole else 'NO'} | {'yes' if one else 'NO'} | {med:.1f} |")
L += ["", f"- {okc} of {len(J['A3'])} runs (36 E1 / E2 runs + 4 gate GOP runs): the GOP in the sender log is the planned one (median keyframe spacing = GOP; every step a whole number of GOPs).", ""]
L += ["## A4. Usability of the K6 runs", "",
      "| class | runs | use |", "|---|---|---|",
      "| E1 sburst on T-BASE, GOP 500 / 2000 x 4 queues | 24 | detector tables (single bottleneck; GOP variation) |",
      "| E4 sburst on T-CHAIN3 x 3 positions x 2 queues | 18 | detector tables (single bottleneck on a 3-hop path) |",
      "| E2 hhier on T-SPLIT4L, GOP 500 / 2000 x pfifo / CoDel | 12 | detector tables and grouping tables (multi-leaf) |",
      "| E3 hconc f050 CoDel / fq_codel, gsize2 n8 CoDel, huneven fq_codel | 12 | detector tables and grouping tables (multi-leaf) |",
      "| gate CALM runs (base GOP 500 / 2000, split4l GOP 500 / 2000, par k2, splitn n8, unevenl, chain first / mid / last) | 10 | calm runs (false alarms on calm traffic) |", "",
      "All 76 runs are usable by the inventory rule (done, raw logs complete, no failed check). The gate runs are calm runs by construction; in earlier campaigns gate runs stayed out of the lists. Here they are offered as the K6 calm row (B2), user decides.", "",
      "## Decisions waiting for the user", "",
      "1. Whether the 10 K6 gate CALM runs serve as the K6 calm row (B2) (proposed) or stay gate-only as in earlier campaigns.",
      "2. Which list (dev / held-out) the K6 grouping runs (E2, E3) join; in Part C they are their own rows."]
(H.parent / 'A-k6.md').write_text("\n".join(L) + "\n")
print(L[-12] if False else "written", okc, len(J['A3']))

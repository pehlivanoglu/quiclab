#!/usr/bin/env python3
"""Tick-level behaviour of the frozen detector's alarm output (user 2026-11-22, questions 1-6), one report per run plus
a summary. Read-only on runs; outputs in refine/tick-stats/.

    tick_stats.py            -> refine/tick-stats/<run>.md for the chosen runs + refine/tick-stats/summary.md

Alarm output of a client at tick k (T = 1 / fps) = 1 if a frozen Shadow v2-owd alarm span covers k*T.
Truth (FLAG):
  emulation: the frozen GT-L label of the flow (step-B rows, 5 ms grid): 'hot' = CONGESTED, 'calm' = CLEAR,
    AMBIGUOUS / NO_DATA ticks are left out of both; group windows = the plan stimuli, members = the run's truth
    nodes (nprc_emu rows; fq_codel nodes are GT-narrowed there, as in every NPR table);
  simulation (no GT-Q at 1000 clients; sampled leaves only elsewhere, not used): 'hot' = inside a plan window of
    the client's leaf or of 'up', start <= t <= end + 1 s; 'calm' = every other tick.
Ticks before the first plan window are left out.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path[:0] = [str(HERE), str(HERE.parent), str(ROOT / "reports")]
OUT = HERE / "refine" / "tick-stats"
COLLAR = 1.0
EMU = ["v4-A4-hhier-def-pfifo-r1", "v4-A4-hhier-def-codel-r1", "v4-A4-hhier-def-pie-r1", "v4-A4-hhier-def-fq_codel-r4",
       "v3-C9-hdepth-tree16-pfifo-r1", "v3-C9-hdepth-tree16-codel-r1", "v4-A6-huneven-def-pfifo-r1",
       "v4-G2-gsize2-n12-pfifo-r1", "v4-A5-hindep-def-codel-r1"]
SIM = ["quic-C1/sim-C-C1-uneven-n100-pfifo-r1", "quic-C1/sim-C-C1-uneven-n100-codel-r1",
       "quic-C1/sim-C-C1-L10-n100-pfifo-r1", "quic-C1/sim-C-C1-L100-n100-codel-r1", "quic-C2/sim-C-C2-L10-n300-pfifo-r1",
       "quic-C3/sim-C-C3-uneven-n1000-pfifo-r1.a2"]


def pct(x, ps=(10, 50, 90)):
    x = np.asarray([v for v in x if v is not None and np.isfinite(v)], float)
    return " / ".join(f"{np.percentile(x, p):.3g}" for p in ps) if len(x) else "-"


def core(name, kind, C, T, t0, t1, spans, hot, calm, windows, events, note):
    """C: clients; spans: c -> [(on, off)]; hot / calm: [len(C), K] bool over ticks t0 + k*T; windows: list of
    (start, end, target, members, is_root); events: list of (ones, na) or None. Returns (markdown, summary dict)."""
    K = hot.shape[1]
    ci = {c: j for j, c in enumerate(C)}
    A = np.zeros((len(C), K), bool)
    starts = defaultdict(list)
    for c, sp in spans.items():
        if c not in ci:
            continue
        for on, off in sp:
            s, e = int(np.ceil((on - t0) / T)), int(np.ceil((off - t0) / T))
            A[ci[c], max(s, 0):max(min(e, K), 0)] = True
            starts[ci[c]].append((on, off))
    L = [f"# Tick-level alarm behaviour: {name} ({kind})\n", note + "\n",
         f"Clients {len(C)}, ticks {K} (T {1000 * T:.1f} ms, {t0:.0f}-{t1:.0f} s), group windows {len(windows)}; "
         f"hot ticks {hot.sum() / max((hot | calm).sum(), 1):.3f} of labelled ticks.\n"]
    S = {"run": name, "kind": kind, "clients": len(C)}
    # 1
    sh_all = A.mean(1)
    sh_calm = np.array([A[j, calm[j]].mean() if calm[j].any() else np.nan for j in range(len(C))])
    sh_hot = np.array([A[j, hot[j]].mean() if hot[j].any() else np.nan for j in range(len(C))])
    L += ["## 1. Share of ticks with output 1, per client\n", "| ticks | mean | p10 / p50 / p90 over clients |",
          "|---|---|---|", f"| all | {sh_all.mean():.3f} | {pct(sh_all)} |",
          f"| calm only | {np.nanmean(sh_calm):.4f} | {pct(sh_calm)} |",
          f"| hot only | {np.nanmean(sh_hot):.3f} | {pct(sh_hot)} |", ""]
    S.update(one_all=sh_all.mean(), one_calm=np.nanmean(sh_calm), one_hot=np.nanmean(sh_hot))
    if events:
        cs = set(C)
        o = [len(set(a) & cs) for a, _ in events]
        n = [len(set(b) & cs) for _, b in events]
        r = sum(o) / max(len(events) * len(C) - sum(n), 1)
        L.append(f"Event matrix (E1-0.5, {len(events)} events): 1s / (1s + 0s) = {r:.3f}; 1s per event p10 / p50 / p90 "
                 f"{pct(o)}; NA share {sum(n) / (len(events) * len(C)):.3f}.\n")
        S["ev_one"] = r
    # 2
    n1 = A.sum(0)
    anyhot = hot.any(0)
    fa_n = (A & calm).sum(0)
    L += [f"## 2. Clients with output 1 per tick (of {len(C)})\n",
          f"Mean {n1.mean():.2f}, p50 {np.median(n1):.0f}, p90 {np.percentile(n1, 90):.0f}, p99 {np.percentile(n1, 99):.0f}, "
          f"max {n1.max()}.\n",
          "| clients at 1 (share of all clients) | all ticks | ticks with no client hot | ticks with a client hot |",
          "|---|---|---|---|"]
    fr = n1 / len(C)
    for lo, hi, lab in ((0, 0, "0"), (1e-9, 0.02, "> 0 - 2 %"), (0.02, 0.1, "2-10 %"), (0.1, 0.3, "10-30 %"),
                        (0.3, 0.6, "30-60 %"), (0.6, 1.0, "60-100 %")):
        m = (fr == 0) if hi == 0 else (fr > lo) & (fr <= hi)
        L.append(f"| {lab} | {m.mean():.3f} | {m[~anyhot].mean() if (~anyhot).any() else float('nan'):.3f} | "
                 f"{m[anyhot].mean() if anyhot.any() else float('nan'):.3f} |")
    L.append(f"\nCalm clients at 1 per tick (false-alarm ticks): mean {fa_n.mean():.2f}, p50 {np.median(fa_n):.0f}, "
             f"p90 {np.percentile(fa_n, 90):.0f}, p99 {np.percentile(fa_n, 99):.0f}, max {fa_n.max()}; ticks with none "
             f"{(fa_n == 0).mean():.3f}.\n")
    S.update(n1_mean=n1.mean(), n1_p50=np.median(n1), n1_p90=np.percentile(n1, 90), none_share=(n1 == 0).mean(),
             fa_n_mean=fa_n.mean(), fa_n_p99=np.percentile(fa_n, 99), fa_n_max=int(fa_n.max()))
    # 3 + 4
    fa_t = (A & calm).sum() / max(calm.sum(), 1)
    miss_t = (~A & hot).sum() / max(hot.sum(), 1)
    ep_c, ep_h, ep_o, len_c, len_h = 0, 0, 0, [], []
    for j, sp in starts.items():
        for on, off in sp:
            k = int(np.ceil((on - t0) / T))
            if not 0 <= k < K:
                continue
            n = max(1, int(np.ceil((off - on) / T)))
            if calm[j, k]:
                ep_c += 1
                len_c.append(n)
            elif hot[j, k] or hot[j, k:k + int(1.0 / T)].any():
                ep_h += 1
                len_h.append(n)
            else:
                ep_o += 1
    # hot runs (truth episodes per client) without any alarm
    hr_n = hr_miss = 0
    for j in range(len(C)):
        h = np.concatenate([[False], hot[j], [False]]).astype(int)
        d = np.diff(h)
        for s, e in zip(np.where(d == 1)[0], np.where(d == -1)[0]):
            if e - s < 3:
                continue
            hr_n += 1
            if not A[j, s:e].any():
                hr_miss += 1
    calm_min = calm.sum() * T / 60
    L += ["## 3. False alarms and missed congestion\n", "| measure | value |", "|---|---|",
          f"| tick level: P(1 \\| calm tick) | {fa_t:.4f} |", f"| tick level: P(0 \\| hot tick) | {miss_t:.3f} |",
          f"| alarm starts in calm time / all starts | {ep_c} / {ep_c + ep_h + ep_o} = {ep_c / max(ep_c + ep_h + ep_o, 1):.3f} "
          f"(starts in unlabelled time: {ep_o}) |",
          f"| alarm starts in calm time per client-minute of calm time | {ep_c / max(calm_min, 1e-9):.3f} |",
          f"| hot runs (>= 3 ticks, per client) with no alarm tick / all | {hr_miss} / {hr_n} = {hr_miss / max(hr_n, 1):.3f} |",
          "", "## 4. Length of one output-1 run (alarm span), ticks\n",
          "The hold rule keeps an alarm on for at least T_clear = max(0.3 s, 2 srtt) after the score falls (0.3 s = 9 ticks).\n",
          "| spans | n | p10 / p50 / p90 ticks | share <= 10 ticks | share > 100 ticks |", "|---|---|---|---|---|"]
    for nm, x in (("starting in or within 1 s before hot time", len_h), ("starting in calm time (false)", len_c)):
        x = np.array(x)
        if len(x):
            L.append(f"| {nm} | {len(x)} | {pct(x)} | {(x <= 10).mean():.2f} | {(x > 100).mean():.2f} |")
    L.append("")
    S.update(fa_tick=fa_t, miss_tick=miss_t, fa_start_share=ep_c / max(ep_c + ep_h + ep_o, 1),
             fa_per_min=ep_c / max(calm_min, 1e-9), hotrun_miss=hr_miss / max(hr_n, 1),
             len_p50=np.median(len_h) if len_h else None, len_p10=np.percentile(len_h, 10) if len_h else None,
             len_p90=np.percentile(len_h, 90) if len_h else None,
             len_c_p50=np.median(len_c) if len_c else None)
    # 5 + 6
    offs, spread, part, alone, child = [], defaultdict(list), [], [], []
    for (ws, we, tg, mem, root) in windows:
        lo, hi = ws, we + COLLAR
        rows = [ci[c] for c in mem if c in ci]
        if not rows:
            continue
        firsts, n_al = [], 0
        for j in rows:
            st = [on for on, off in starts[j] if on <= hi and off >= lo]
            if st:
                n_al += 1
                if min(st) >= lo:
                    firsts.append(min(st))
        part.append((tg, len(rows), n_al / len(rows), root))
        if len(firsts) >= 2:
            f = np.array(firsts)
            offs += list(np.abs(np.round((f - np.median(f)) / T)))
            b = "2-12" if len(rows) <= 12 else "13-100" if len(rows) <= 100 else "101+"
            spread[b].append((f.max() - f.min()) / T)
        if root:
            continue
        ms = set(mem)
        anc = [w for w in windows if w[3] > ms and w[0] <= hi and w[1] + COLLAR >= lo]
        if anc:
            continue
        s, e = max(int(np.ceil((lo - t0) / T)), 0), min(int(np.ceil((hi - t0) / T)), K)
        if e <= s:
            continue
        calm_rows = [j for j in range(len(C)) if C[j] not in ms and not hot[j, s:e].any() and calm[j, s:e].mean() > 0.5]
        if calm_rows:
            st = [any(lo <= on <= hi for on, off in starts[j]) for j in calm_rows]
            alone.append((n_al / len(rows), float(np.mean(st)), len(calm_rows)))
        # sibling sub-groups inside the same parent: parent windows split by children
    offs = np.array(offs)
    L += ["## 5. Do members of one congested group start in the same tick?\n",
          "Per group window: each member's first alarm start in [start, end + 1 s] (members already alarming at the "
          "window start are left out); offset from the window's median start, in ticks.\n",
          "| measure | value |", "|---|---|",
          "| share of members within 0 / 1 / 2 / 5 / 10 / 30 ticks of the median | "
          + (" / ".join(f"{(offs <= k).mean():.2f}" for k in (0, 1, 2, 5, 10, 30)) if len(offs) else "-") + " |",
          f"| abs offset p50 / p90 / p99 ticks | {pct(offs, (50, 90, 99))} |"]
    for b in ("2-12", "13-100", "101+"):
        if spread[b]:
            L.append(f"| first-to-last start spread, groups of {b} (windows {len(spread[b])}), p50 / p90 ticks | "
                     f"{pct(spread[b], (50, 90))} |")
    L.append("")
    S.update(off0=(offs <= 0).mean() if len(offs) else None, off1=(offs <= 1).mean() if len(offs) else None,
             off2=(offs <= 2).mean() if len(offs) else None, off5=(offs <= 5).mean() if len(offs) else None,
             off_p90=np.percentile(offs, 90) if len(offs) else None)
    L += ["## 6. Sub-groups\n", "### 6a. A sub-group window with no window of a larger group around it\n",
          "Own members with an alarm in the window, against clients outside it that are calm in the window (GT / plan) "
          "and have an alarm START in it.\n",
          "| windows | own members alarming, mean | calm outside clients with an alarm start, mean | calm outside clients per window |",
          "|---|---|---|---|"]
    if alone:
        a = np.array(alone)
        L.append(f"| {len(a)} | {a[:, 0].mean():.3f} | {a[:, 1].mean():.4f} | {a[:, 2].mean():.1f} |")
        S.update(alone_n=len(a), alone_own=a[:, 0].mean(), alone_out=a[:, 1].mean())
    else:
        L.append("| 0 | - | - | - |")
    L += ["", "### 6b. Inside a congested group: share of its members with an alarm\n",
          "| group | windows | share alarming p10 / p50 / p90 | windows where all alarm | windows where under half alarm |",
          "|---|---|---|---|---|"]
    by = defaultdict(list)
    for tg, n, s, root in part:
        by[f"{tg} ({n})" if len({x[0] for x in part}) <= 12 else ("root" if root else f"size {'2-12' if n <= 12 else '13-100' if n <= 100 else '101+'}")].append(s)
    for k in sorted(by):
        x = np.array(by[k])
        L.append(f"| {k} | {len(x)} | {pct(x)} | {(x >= 1).mean():.2f} | {(x < 0.5).mean():.2f} |")
    allp = np.array([s for _, _, s, _ in part]) if part else np.array([np.nan])
    S.update(all_alarm=(allp >= 1).mean(), part_mean=np.nanmean(allp))
    L.append("")
    return "\n".join(L) + "\n", S


# ----------------------------------------------------------------------------------------------------------- loaders
def emu(run, rows, sb):
    r = rows[run]
    j = sb[run]
    T = 1 / 30
    C = list(r["clients"])
    truth = {n: set(v["members"]) for n, v in r["truth"].items()}
    allc = set(C)
    stim = j["stimuli"]
    t0 = min(s[0] for s in stim)
    t1 = float(j["duration"])
    K = int((t1 - t0) / T)
    tk = t0 + np.arange(K) * T
    hot = np.zeros((len(C), K), bool)
    calm = np.zeros((len(C), K), bool)
    spans = {}
    for i, c in enumerate(C):
        f = j["flows"].get(c)
        if not f:
            continue
        code = f["code"] if isinstance(f["code"], list) else json.loads(f["code"])
        g = np.full(int(t1 / 0.005) + 2, -1, np.int8)
        for st, a, n in code:
            g[a:a + n] = st
        idx = np.minimum((tk / 0.005).astype(int), len(g) - 1)
        hot[i] = g[idx] == 2
        calm[i] = g[idx] == 0
        sp = f["spans"] if isinstance(f["spans"], list) else json.loads(f["spans"])
        spans[c] = [tuple(x) for x in sp]
    windows = []
    for s in stim:
        tg = s[2]
        if tg not in truth:
            continue
        windows.append((float(s[0]), float(s[1]), tg, truth[tg] & allc, truth[tg] >= allc))
    events = [(e["ones"], e["na"]) for e in r["cands"]["E1-0.5"]]
    note = (f"AQM {r.get('aqm')}, truth nodes " + ", ".join(f"{n} {len(m)}" for n, m in truth.items())
            + ". Truth: frozen GT-L label (hot = CONGESTED, calm = CLEAR).")
    return core(run, "emulation", C, T, t0, t1, spans, hot, calm, windows, events, note)


def sim(rel):
    import sim_groups as SG
    rd = ROOT / "simulation" / "runs" / "stageC-quic" / rel
    clients, events, leaves = SG.setup(rd)
    z = np.load(rd / "sim" / "qdelay-ticks.npz")
    names = [str(x) for x in z["clients"]]
    T = float(z["T"])
    C = [c for c in clients if c in set(names)]
    w = json.loads(SG.read_text(rd / "grouping" / "windows.json"))
    t0 = min(x["start"] for x in w)
    t1 = z["F1"].shape[1] * T
    K = int((t1 - t0) / T)
    tk = t0 + np.arange(K) * T
    leaf_of = {c: n for n, m in leaves.items() for c in m}
    ci = {c: i for i, c in enumerate(C)}
    hot = np.zeros((len(C), K), bool)
    windows = []
    for x in w:
        mem = set(C) if x["target"] == "up" else set(leaves.get(x["target"], ()))
        windows.append((x["start"], x["end"], x["target"], mem, x["target"] == "up"))
        m = (tk >= x["start"]) & (tk <= x["end"] + COLLAR)
        rows = [ci[c] for c in mem if c in ci]
        hot[np.ix_(rows, np.where(m)[0])] = True
    calm = ~hot
    spans = defaultdict(list)
    for a, on, off in zip(z["alarm_client"], z["alarm_on"], z["alarm_off"]):
        spans[names[a]].append((float(on), float(off)))
    note = (f"Leaves {len(leaves)} under 'up' (flat), sizes {sorted((len(m) for m in leaves.values()), reverse=True)}. "
            "Truth: plan windows + 1 s collar (hot), every other tick calm.")
    return core(rd.name, "simulation", C, T, t0, t1, spans, hot, calm, windows,
                [(e["ones"], e["na"]) for e in events], note)


def main():
    import nprc_emu as NE
    OUT.mkdir(parents=True, exist_ok=True)
    rows = {json.loads(x)["run"]: json.loads(x) for x in NE.in_scope_multi()}
    sb = {}
    with (ROOT / "reports" / "scoring-audit-2026-11-19" / "stepb" / "rows.jsonl").open() as fh:
        for x in fh:
            n = x[9:x.find('"', 9)]
            if n in EMU:
                sb[n] = json.loads(x)
    S = []
    for run in EMU:
        md, s = emu(run, rows, sb)
        (OUT / f"{run}.md").write_text(md)
        S.append(s)
        print("done", run, flush=True)
    for rel in SIM:
        md, s = sim(rel)
        (OUT / f"{Path(rel).name}.md").write_text(md)
        S.append(s)
        print("done", rel, flush=True)
    f = lambda v, d=3: "-" if v is None or (isinstance(v, float) and not np.isfinite(v)) else f"{v:.{d}f}"  # noqa: E731
    L = ["# Tick-level alarm behaviour: summary over the chosen runs (2026-11-22)\n", __doc__.split("\n\n", 2)[2].strip() + "\n",
         "One row per run; details in <run>.md next to this file.\n",
         "| run | clients | 1: share of ticks at 1 all / calm / hot | event matrix 1 share | 2: clients at 1 per tick mean / p50 / p90; ticks with none | "
         "calm clients at 1 per tick mean / p99 / max | 3: P(1 \\| calm tick) / P(0 \\| hot tick) | false starts share; per calm client-min | "
         "hot runs missed | 4: span ticks p10 / p50 / p90 (false span p50) | 5: within 0 / 1 / 2 / 5 ticks; p90 | "
         "6a: alone windows, own / calm outside | 6b: windows all alarm; mean share |",
         "|---" * 13 + "|"]
    for s in S:
        L.append(f"| {s['run']} ({s['kind'][:3]}) | {s['clients']} | {f(s['one_all'])} / {f(s['one_calm'], 4)} / {f(s['one_hot'])} | "
                 f"{f(s.get('ev_one'))} | {f(s['n1_mean'], 1)} / {f(s['n1_p50'], 0)} / {f(s['n1_p90'], 0)}; {f(s['none_share'])} | "
                 f"{f(s['fa_n_mean'], 2)} / {f(s['fa_n_p99'], 0)} / {s['fa_n_max']} | {f(s['fa_tick'], 4)} / {f(s['miss_tick'])} | "
                 f"{f(s['fa_start_share'])}; {f(s['fa_per_min'])} | {f(s['hotrun_miss'])} | "
                 f"{f(s['len_p10'], 0)} / {f(s['len_p50'], 0)} / {f(s['len_p90'], 0)} ({f(s['len_c_p50'], 0)}) | "
                 f"{f(s['off0'], 2)} / {f(s['off1'], 2)} / {f(s['off2'], 2)} / {f(s['off5'], 2)}; {f(s['off_p90'], 0)} | "
                 f"{s.get('alone_n', 0)}: {f(s.get('alone_own'), 2)} / {f(s.get('alone_out'), 4)} | "
                 f"{f(s['all_alarm'], 2)}; {f(s['part_mean'], 2)} |")
    (OUT / "summary.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()

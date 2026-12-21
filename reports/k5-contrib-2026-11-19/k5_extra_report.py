"""K5 additions report (k5_extra.py rows): 6 a controller first-reduction rule at 0 / 5 / 10 / 20 %, 6 b the gate runs,
A adaptation from adapt.csv. Numbers only; no threshold is chosen."""
from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import k5_report as R  # noqa: E402

FR = ("0.0", "0.05", "0.1", "0.2")
LADDER = (0.5, 1.0, 2.5, 5.0, 8.0, 12.0)


def q(a, p, ms=False):
    a = [x for x in a if x is not None and math.isfinite(x)]
    if not a:
        return "-"
    v = float(np.percentile(a, p))
    return f"{v * 1e3:.0f}" if ms else f"{v:.2f}"


def key(r):
    try:
        return R.cell_key(r)
    except Exception:  # noqa: BLE001
        return None


def main():
    X = [json.loads(x) for x in (HERE / "extra" / "rows.jsonl").read_text().splitlines() if x.strip()]
    G = [json.loads(x) for x in (HERE / "gate" / "rows.jsonl").read_text().splitlines() if x.strip()]
    err = [r["run"] for r in X + G if "error" in r]
    X = [r for r in X if "error" not in r and "-GATE-" not in r["run"]]     # gate runs: section 6 b
    for r in X:
        r["_k"] = key(r)
    L = ["# K5 additions (2026-11-21): controller reduction rule at 5 / 10 / 20 %, gate runs, adaptation from adapt.csv\n",
         __import__("k5_extra").__doc__.split("\n\n", 2)[2].strip() + "\n",
         f"Runs: {len(X)} (K5 {sum(1 for r in X if 'K5' in r['campaign'])} incl. the 3 re-runs as main rows, "
         f"reference cells {sum(1 for r in X if 'K5' not in r['campaign'])}), gate runs {len(G)}. Errors: {len(err)}"
         f"{' ' + ', '.join(err) if err else ''}. Client disconnects: see the K5 report (0 of 185); gate runs below.\n",
         "Footnotes (user 2026-11-21: mark, no re-run): (a) v4-G1-hhier-bbr-b1000-on-red-r2: the original overlapped "
         "analysis batches (check B: CPU idle p50 0.140 below the clean cell value); its re-run is the row used. "
         "(b) v4-G1-hhier-copa-b1000-on-red-r1: overlapped the A.4 batch (check B: CPU idle p50 0.124 below the clean "
         "cell value); kept in the rows, flagged. (c) v4-G2-hhier-copa-b1000-off-red: the original r2 and its re-run "
         "differ beyond the seed yardstick (check A: delay p90 +116 ms, on at harm 0.944 vs 1.000, SETS events +7) with "
         "only 2.5 min of overlap, so the overlap does not explain it; the re-run is the row used. (The third check-B run, "
         "K3 L6 ppar codel r2, is in the unseen L6 block and in no table.)\n"]

    # ---------------------------------------------------------------- 6 a
    L.append("## 6 a. Controller's first reduction after an alarm start: f = 0 (K5 report rule) / 5 / 10 / 20 % below the "
             "value at the alarm start\n")
    L.append("BBR: bw_est_bps; Copa: pacing_bps (cc.csv). Per alarm of a video client (frozen detector). Times ms p50 / p90; "
             "'none' = no reduction of that size before the alarm episode ends (share of alarms).\n")
    L.append("Next to it (adaptation-on rows): the adaptation's own first scale cut after the alarm start (adapt.csv, the "
             "K5 report rule: first row with scale below its value at the alarm start; 'none' = no cut before the alarm "
             "ends), from the same alarms.\n")
    L.append("| CC | block | queue limit | adaptation | runs | alarms | " + " | ".join(
        f"controller f {int(float(f) * 100)} %: p50 / p90 ms, none" for f in FR) +
        " | scale cut: p50 / p90 ms, none | footnote |")
    L.append("|---" * 7 + "|---" * len(FR) + "|---|")
    AD = {}
    for sub in ("k5", "k5rerun"):
        for x in (HERE / sub / "rows.jsonl").read_text().splitlines():
            if x.strip():
                rr = json.loads(x)
                if "error" not in rr and (sub == "k5rerun" or rr["run"] not in R.RERUN):
                    AD[rr["run"]] = (rr.get("alarm_spans") or {}, rr.get("sender") or {})
    sc_cut = defaultdict(list)
    for r in X:
        k = r["_k"]
        if not k or not k["adapt"] or r["run"] not in AD:
            continue
        gk = (k["cc"], k["type"], k["buf"], "on")
        sp, snd = AD[r["run"]]
        for s, al in sp.items():
            ad = (snd.get(s) or {}).get("adapt")
            if not ad or s == "sub-ctrl":
                continue
            ts, vs = np.array(ad["t"]), np.array(ad["scale"])
            for a, b in al:
                if a < 5.0:
                    continue
                sc_cut[gk].append(R.first_below(ts, vs, a, b))
    g = defaultdict(lambda: {"runs": set(), **{f: [] for f in FR}})
    for r in X:
        k = r["_k"]
        if not k:
            continue
        gk = (k["cc"], k["type"], k["buf"], "on" if k["adapt"] else "off")
        for s, c in r["cc_cut"].items():
            g[gk]["runs"].add(r["run"])
            for f in FR:
                g[gk][f] += c["cuts"][f]
    foot = {("bbr", "hhier", 1000, "on"): "a", ("copa", "hhier", 1000, "on"): "b", ("copa", "hhier", 1000, "off"): "c"}
    for gk in sorted(g):
        v = g[gk]
        n = len(v["0.0"])
        cells = []
        for f in FR:
            a = [x for x in v[f] if x is not None]
            cells.append(f"{q(a, 50, True)} / {q(a, 90, True)}, {(n - len(a)) / n:.2f}" if n else "-")
        sc_ = sc_cut.get(gk)
        scs = "-"
        if sc_:
            a_ = [x for x in sc_ if x is not None]
            scs = f"{q(a_, 50, True)} / {q(a_, 90, True)}, {(len(sc_) - len(a_)) / len(sc_):.2f} (n {len(sc_)})"
        L.append(f"| {gk[0]} | {gk[1]} | {gk[2]} | {gk[3]} | {len(v['runs'])} | {n} | " + " | ".join(cells) +
                 f" | {scs} | {foot.get(gk, '')} |")
    L.append("")

    # ---------------------------------------------------------------- A
    ad = [r for r in X if r["adapt"]]
    L.append("## A. Adaptation from adapt.csv (adaptation-on runs; x = 0.85, floor = 0.3)\n")
    chk = [c["scale_check"] for r in ad for c in r["clients"].values() if c.get("scale_check") is not None]
    L.append(f"Check: scale = clamp(x * estimate / nominal, floor, 1) on {np.mean(chk) * 100:.2f} % of the adapt rows "
             f"with an estimate (mean over {len(chk)} clients; min {min(chk):.4f}).\n")
    L.append("### Calm time (outside every GT-Q collar of the client): does the adaptation cut without congestion?\n")
    L.append("| CC | AQM | client rate Mb/s | clients | calm client-min | share of calm time with scale < 1 (pooled) | "
             "scale p50 / p10 / min (median over clients; min = lowest) | estimate / nominal p5 / p50 / p95 (median over "
             "clients) |")
    L.append("|---" * 8 + "|")
    g = defaultdict(list)
    for r in ad:
        k = r["_k"]
        for s, c in r["clients"].items():
            if c.get("calm_scale_p"):
                rc = min(LADDER, key=lambda z: abs(z - c["nominal_bps"] / 1e6))
                g[(k["cc"], k["aqm"], rc)].append(c)
    for gk in sorted(g):
        cs = g[gk]
        cm = sum(c["calm_s"] for c in cs)
        b1 = sum(c["calm_below1"] * c["calm_s"] for c in cs) / cm if cm else math.nan
        sp = np.array([c["calm_scale_p"] for c in cs])
        en = np.array([c["calm_est_nom_p"] for c in cs])
        L.append(f"| {gk[0]} | {gk[1]} | {gk[2]} | {len(cs)} | {cm / 60:.0f} | {b1:.4f} | "
                 f"{np.median(sp[:, 0]):.3f} / {np.median(sp[:, 1]):.3f} / {sp[:, 2].min():.3f} | "
                 f"{np.median(en[:, 0]):.2f} / {np.median(en[:, 1]):.2f} / {np.median(en[:, 2]):.2f} |")
    L.append("")
    L.append("### Per forward GT-Q episode\n")
    L.append("| CC | AQM | episodes | GT-Q onset -> first cut ms p50 / p90 | no cut before t1 | lowest scale p50 / p10 / min | "
             "share of episode time at the floor: mean, episodes reaching it | t1 -> scale back at 1 ms p50 / p90 | "
             "not back before the run ends |")
    L.append("|---" * 9 + "|")
    g = defaultdict(list)
    for r in ad:
        k = r["_k"]
        for s, c in r["clients"].items():
            for e in c.get("episodes", []):
                g[(k["cc"], k["aqm"])].append(e)
                g[(k["cc"], "all")].append(e)
    for gk in sorted(g, key=lambda z: (z[0], z[1] != "all", z[1])):
        es = g[gk]
        n = len(es)
        cut = [e["cut_s"] for e in es if e["cut_s"] is not None]
        mn = [e["min_scale"] for e in es]
        fl = [e["floor_share"] for e in es]
        b1 = [e["back1_s"] for e in es if e["back1_s"] is not None]
        L.append(f"| {gk[0]} | {gk[1]} | {n} | {q(cut, 50, True)} / {q(cut, 90, True)} | {(n - len(cut)) / n:.2f} | "
                 f"{q(mn, 50)} / {q(mn, 10)} / {min(mn):.2f} | {np.mean(fl):.3f}, {sum(x > 0 for x in fl) / n:.3f} | "
                 f"{q(b1, 50, True)} / {q(b1, 90, True)} | {(n - len(b1)) / n:.3f} |")
    L.append("")
    L.append("### Copa adaptation runs: longest time from a GT-Q episode end to scale back at 1, per run (all runs, "
             "sorted)\n")
    L.append("| run | episodes | longest t1 -> back at 1 s (client) | episodes not back before the run ends | share of calm "
             "time with scale < 1 |")
    L.append("|---|---|---|---|---|")
    rows = []
    for r in ad:
        if r["_k"]["cc"] != "copa":
            continue
        es = [(e, s) for s, c in r["clients"].items() for e in c.get("episodes", [])]
        lng = max(((e["back1_s"] if e["back1_s"] is not None else e["back1_censor_s"], s, e["back1_s"] is None)
                   for e, s in es), default=(0.0, "-", False))
        cm = sum(c.get("calm_s", 0) for c in r["clients"].values())
        b1 = sum((c.get("calm_below1") or 0) * c.get("calm_s", 0) for c in r["clients"].values()) / cm if cm else math.nan
        rows.append((lng[0], r["run"], len(es), lng, sum(e["back1_s"] is None for e, _ in es), b1))
    for v, run, n, lng, cen, b1 in sorted(rows, reverse=True):
        L.append(f"| {run} | {n} | {lng[0]:.2f}{' (censored)' if lng[2] else ''} ({lng[1]}) | {cen} | {b1:.4f} |")
    L.append("")

    # ---------------------------------------------------------------- 6 b
    L.append("## 6 b. Gate runs (sub-d; scored with the K5 code, k5_contrib._worker)\n")
    L.append("| run | errors | clients ended early | precision (GT-Q) | on at harm (n) | L_obs p50 / p90 ms | not detected | "
             "alarms (video clients) | adaptation: alarm -> first reduction ms p50 / p90, none | recovery after stimulus ms "
             "p50 / p90, none | sender drops (bytes share) |")
    L.append("|---" * 11 + "|")
    dis = {}
    for x in (R.ROOT / "reports" / "disconnect-2026-11-20" / "rows.jsonl").read_text().splitlines():
        j = json.loads(x)
        dis[j["run"]] = j
    for r in G:
        if "error" in r:
            L.append(f"| {r['run']} | {r['error']} |" + " - |" * 9)
            continue
        dm = R.det_metrics([r])
        r["campaign"] = r.get("campaign") or "2026-11-19_2213_v4-K5"
        sm = R.sender_metrics(r)
        ar = sm["adapt_red"]
        rc = sm["recovery"]
        early = dis.get(r["run"], {}).get("early")
        L.append(f"| {r['run']} | 0 | {len(early) if early else 0} | {dm['P']:.3f} | {dm['HARM']:.3f} ({dm['hn']}) | "
                 f"{dm['Lobs50']:.0f} / {dm['Lobs90']:.0f} | {dm['cens']:.3f} | {sm['alarms']} | "
                 + (f"{q(ar, 50, True)} / {q(ar, 90, True)}, {sm['adapt_none']}" if (ar or sm["adapt_none"]) else "-")
                 + " | " + (f"{q(rc, 50, True)} / {q(rc, 90, True)}, {sm['recovery_none']}" if (rc or sm["recovery_none"])
                            else "-")
                 + (f" | {sm['drop_bytes'] / sm['prod_bytes']:.3f} |" if sm["prod_bytes"] else " | - |"))
    L.append("")
    (HERE / "extra-report.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()

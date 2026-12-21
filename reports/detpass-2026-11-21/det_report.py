#!/usr/bin/env python3
"""Reports from the detector pass (scores.json from det_score.py + rows/rows.jsonl). Numbers only, no thresholds chosen.

    det_report.py item4    -> item4-baselines.md, item4-baselines.csv
    det_report.py item5    -> item5-contribution.md
    det_report.py item6    -> item6-masks.md
    det_report.py item9    -> item9-symcap-detector.md
"""
from __future__ import annotations

import csv
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "reports"))
import dettab as T  # noqa: E402

SC = None
FEATS = ("F1", "F2", "F3", "loss")
BASE = ["v2-owd", "D1-bw", "D1-pacing", "D1-cwnd", "D2-gcc", "D2-gcc-frame", "D2-v1-gcc-floor500",
        "D2-v1-gcc-floor350", "D2-v1-gcc-floor200", "D2-v1-gcc-floor0", "D4-rfc8382", "D4-rfc8382-noloss", "D5-v1"]
D3 = [f"D3-{x}ms-{y}ms" for x in ("5", "10", "20") for y in (100, 200, 500)]
LAB = {"v2-owd": "v2-owd (frozen)", "D1-bw": "D1-bw (BBR own: bw estimate)", "D1-pacing": "D1-pacing (BBR own)",
       "D1-cwnd": "D1-cwnd (controller cwnd)", "D2-gcc": "D2-gcc (GCC, packets)", "D2-gcc-frame": "D2-gcc-frame",
       "D4-rfc8382": "D4-rfc8382 (RFC 8382 step 1)", "D5-v1": "D5-v1 (Shadow v1)"}
DISC = ("Client disconnects (standing rule): 0 of 546 runs had a client whose connection ended early (step-B report).")
FOOT = ("Footnotes (user 2026-11-21): none of the three check-B runs (K3 L6 ppar codel r2: unseen block; K5 G1 bbr red r2,"
        " G1 copa red r1) and not the check-A G2 copa red cell are in these 546 runs.")


def sc():
    global SC
    if SC is None:
        SC = json.loads((HERE / "scores.json").read_text())
    return SC


def rows():
    for x in (HERE / "rows" / "rows.jsonl").read_text().splitlines():
        if x.strip() and '"error"' not in x[:300]:
            yield json.loads(x)


def tbl(dets, g, labels=None):
    L = [T.HEAD, "|---" * 13 + "|"]
    for d in dets:
        m = sc().get(d, {}).get(g)
        if m:
            L.append(T.row((labels or LAB).get(d, d), m))
    return L


def groups_like(prefix):
    gs = set()
    for d in sc().values():
        gs |= {g for g in d if g.startswith(prefix)}
    return sorted(gs)


def header(title, extra=""):
    return [f"# {title}\n", DISC + "\n", FOOT + "\n",
            "Scoring: reports/dettab.py = the scoring audit's current-rule scorer (stepb_report.flow_score / gtq_score, "
            "unchanged); columns as the standing table (delay curve and censored p90 next to p50 / p90; stimulus recall "
            "next to onset and alarm-on recall; three-way split of GT-L misses). " + extra + "\n",
            (HERE / "check.md").read_text() if (HERE / "check.md").exists() else ""]


# ---------------------------------------------------------------------------------------------------------- item 4

def item4():
    L = header("Item 4: detector baselines on the 546 in-scope runs (v3, K1, K2, K3, re-runs; 2026-11-21)",
               "Detectors: R2 code (reports/detector-r2-2026-11-16/r2.py) unchanged, no tuning; constants as R2 "
               "(D1 0.9 x max over 5 s, v1 rule, FLAG; D3 grid X 5 / 10 / 20 ms x Y 100 / 200 / 500 ms (P), all nine "
               "shown, none chosen; RFC 8382 T 0.35 s, N 50, M 30, c_s 0.1, c_h 0.3, p_l 0.05 (FLAG)). D1-bw has no "
               "BBR estimate on Copa flows: those flows are out of its rows (D1-cwnd / D1-pacing read Copa's own state); "
               "D2-gcc-frame needs a client frame log (sub-ctrl has none).")
    for g, title in (("all", "All runs"),):
        L += [f"## {title}\n"] + tbl(BASE + D3, g) + [""]
    for prefix, title in (("CC ", "By controller"), ("AQM x CC ", "By AQM x controller"), ("campaign ", "By campaign")):
        L.append(f"## {title}\n")
        for g in groups_like(prefix):
            if g.startswith("AQM x CC") and g.endswith("copa") is False and g.endswith("bbr") is False:
                continue
            L += [f"### {g}\n"] + tbl(BASE + ["D3-10ms-200ms"], g) + [""]
    L.append("Per block (every detector, every block) and the full D3 grid per group: item4-baselines.csv.\n")
    (HERE / "item4-baselines.md").write_text("\n".join(L) + "\n")
    keys = ["runs", "P_Q", "HARM", "hn", "LOBS50", "LOBS90", "KQ90", "R", "AON", "stimR", "FA", "D50", "D90", "KM90",
            "miss_on", "miss_later", "miss_none", "ep"]
    with open(HERE / "item4-baselines.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["detector", "group"] + keys + [f"curve_q_{x}" for x in T.CURVE_X])
        for d, gs in sorted(sc().items()):
            for g, m in sorted(gs.items()):
                w.writerow([d, g] + [m.get(k) for k in keys] + list(m["curve_q"]))
    print("\n".join(L[:40]))


# ---------------------------------------------------------------------------------------------------------- item 5

def item5():
    L = header("Item 5: per-signal contribution (K1 / v3 / K2 / K3 in-scope runs), per-tick correlation, and the "
               "detector with F3 or loss removed (2026-11-21)",
               "Signals (scripts/shadow_v2_step1.py, shadow_v2_step3.py): F1 = RTT above its running minimum (level), "
               "F2 = change of F1 over 2 ticks (slope), F3 = growth of the sender backlog over 30 ticks per delivered "
               "rate (slope), loss = loss-rate score (level), added to G only through the F1-level gate.")
    # contribution per AQM x CC, single-bottleneck vs other
    acc = defaultdict(lambda: {"r2": defaultdict(list), "pos": defaultdict(list), "drive": Counter(), "n": 0})
    corr = defaultdict(lambda: {g: {"n": 0, "s": np.zeros(4), "ss": np.zeros((4, 4))} for g in ("calm", "first", "rest")})
    alarms_cmp = defaultdict(lambda: defaultdict(list))
    for r in rows():
        aqm = r["run"].rsplit("-r", 1)[0].split("-")[-1]
        cc = "copa" if "copa" in r["run"] else "bbr"
        camp = r["campaign"].split("_")[-1].replace("v4-", "")
        for key in ((camp, aqm, cc), ("all", aqm, cc), ("all", "all", cc)):
            for s, al in r["contrib"].items():
                for a in al:
                    G = a["G"]
                    if not G:
                        continue
                    tp = sum(a["pos"].values())
                    for f in FEATS:
                        acc[key]["r2"][f].append((a["pos"][f] + a["neg"][f]) / G)
                        if tp > 0:
                            acc[key]["pos"][f].append(a["pos"][f] / tp)
                    acc[key]["drive"][max(FEATS, key=lambda f: a["pos"][f])] += 1
                    acc[key]["n"] += 1
            for s, c in r["corr"].items():
                for g, v in c.items():
                    z = corr[key][g]
                    z["n"] += v["n"]
                    z["s"] += np.array(v["s"])
                    z["ss"] += np.array(v["ss"])
            # F3 / loss: does the frozen alarm exist without them (start within 1 s), and how long it lasts
            for s, fz in r["spans"]["v2-owd"].items():
                for name in ("no-F3@G", "no-loss@G", "abl:no-F3", "abl:no-loss"):
                    other = r["spans"].get(name, {}).get(s, [])
                    for a, b in fz:
                        if a < 5.0:
                            continue
                        m = [(x, y) for x, y in other if abs(x - a) <= 1.0]
                        ov = sum(max(0.0, min(b, y) - max(a, x)) for x, y in other)
                        alarms_cmp[key][name].append((bool(m), (m[0][0] - a) if m else None, ov / (b - a) if b > a else 1.0))
    L.append("## Per-alarm contribution of the frozen detector (R2 normalisation: signed tick sum / G at the alarm | "
             "positives only: positive sum / all positive sums); driving signal = largest positive sum\n")
    L.append("| campaign | AQM | CC | alarms | F1 | F2 | F3 | loss | F1+ | F2+ | F3+ | loss+ | driving F1 / F2 / F3 / loss |")
    L.append("|---" * 13 + "|")
    for key in sorted(acc, key=lambda k: (k[0] != "all", k)):
        a = acc[key]
        if not a["n"]:
            continue
        mr = [np.mean(a["r2"][f]) for f in FEATS]
        mp = [np.mean(a["pos"][f]) if a["pos"][f] else math.nan for f in FEATS]
        dv = " / ".join(f"{a['drive'][f] / a['n']:.3f}" for f in FEATS)
        L.append(f"| {key[0]} | {key[1]} | {key[2]} | {a['n']} | " + " | ".join(f"{x:.3f}" for x in mr) + " | " +
                 " | ".join(f"{x:.3f}" for x in mp) + f" | {dv} |")
    L.append("")
    L.append("## Per-tick correlation of the signal scores (s_f of F1, F2, F3 and the raw loss score L; unmasked ticks "
             "with data); calm = outside every GT-L episode; first = the first 1 s of a GT-L episode (P); rest = the "
             "rest of the episode. Pearson r, pooled over flows.\n")
    L.append("| campaign | AQM | CC | part | ticks | r F1-F2 | r F1-F3 | r F1-L | r F2-F3 | r F2-L | r F3-L | mean F1 / F2 / F3 / L |")
    L.append("|---" * 12 + "|")
    pairs = [(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)]
    for key in sorted(corr, key=lambda k: (k[0] != "all", k)):
        if key[0] != "all":
            continue
        for g in ("calm", "first", "rest"):
            z = corr[key][g]
            n = z["n"]
            if n < 2:
                continue
            mu = z["s"] / n
            cov = z["ss"] / n - np.outer(mu, mu)
            sd = np.sqrt(np.maximum(np.diag(cov), 0))
            rr = [cov[i, j] / (sd[i] * sd[j]) if sd[i] > 0 and sd[j] > 0 else math.nan for i, j in pairs]
            L.append(f"| {key[0]} | {key[1]} | {key[2]} | {g} | {n} | " + " | ".join(f"{x:.3f}" for x in rr) +
                     " | " + " / ".join(f"{x:.3f}" for x in mu) + " |")
    L.append("")
    L.append("## Detector with F3 removed and with loss removed (replay, second column; frozen detector not edited)\n")
    L.append("Rows: no-F3@G / no-loss@G = the frozen structure without F3 / without the loss term at the FROZEN G_ref; "
             "abl:no-F3 / abl:no-loss = the same with R2's refitted G_ref (frozen G_ref rule on the v3 calm runs, "
             "reports/detector-r2-2026-11-16/gref.json); abl:ref = the frozen structure refitted the same way.\n")
    dets = ["v2-owd", "no-F3@G", "abl:no-F3", "no-loss@G", "abl:no-loss", "abl:ref"]
    for g in ["all"] + groups_like("AQM x CC "):
        L += [f"### {g}\n"] + tbl(dets, g) + [""]
    L.append("## Where F3 or loss starts or keeps an alarm: frozen alarm starts (after warm-up) against the variant\n")
    L.append("Matched = the variant has an alarm start within 1 s of the frozen start (P); start shift = variant start - "
             "frozen start over matched alarms; covered = share of the frozen alarm's duration that the variant's "
             "alarms also cover (p50 / p10).\n")
    L.append("| AQM | CC | variant | frozen alarms | matched | start shift p50 / p90 ms | covered p50 / p10 |")
    L.append("|---" * 7 + "|")
    for key in sorted(alarms_cmp, key=lambda k: (k[0] != "all", k)):
        if key[0] != "all":
            continue
        for name in ("no-F3@G", "abl:no-F3", "no-loss@G", "abl:no-loss"):
            A = alarms_cmp[key][name]
            if not A:
                continue
            mt = [x for x in A if x[0]]
            shf = [x[1] for x in mt]
            cv = [x[2] for x in A]
            L.append(f"| {key[1]} | {key[2]} | {name} | {len(A)} | {len(mt) / len(A):.3f} | "
                     f"{np.percentile(shf, 50) * 1e3:.0f} / {np.percentile(shf, 90) * 1e3:.0f} | "
                     f"{np.percentile(cv, 50):.3f} / {np.percentile(cv, 10):.3f} |" if shf else
                     f"| {key[1]} | {key[2]} | {name} | {len(A)} | 0 | - | - |")
    L.append("")
    (HERE / "item5-contribution.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:60]))


# ---------------------------------------------------------------------------------------------------------- item 6

def item6():
    L = header("Item 6: the frozen detector with BBR masks off (2026-11-21)",
               "Masks (shadow/Detector.cpp updateMask, one label per ACK in priority relay_saturated > startup > "
               "probe_rtt > post_probe_rtt; startup includes Drain and stops masking once the flow has been "
               "app-limited in Startup for kStartupSettleUs): a masked tick adds nothing to G and holds it. "
               "mask-off:M = the frozen detector at the frozen G_ref with ticks masked only by the other labels; "
               "no-masks@G = all off. Per-ACK labels are exclusive, so an ACK hidden by a higher-priority label is not "
               "seen under the lower one (approximation for the per-mask rows).")
    act = defaultdict(lambda: Counter())
    on = defaultdict(lambda: Counter())
    chk = Counter()
    for r in rows():
        aqm = r["run"].rsplit("-r", 1)[0].split("-")[-1]
        cc = "copa" if "copa" in r["run"] else "bbr"
        for s, m in r["mask_activity"].items():
            for lab, ph, c in m["ticks"]:
                act[(cc, aqm)][(lab or "none", ph)] += c
                act[(cc, "all")][(lab or "none", ph)] += c
            for lab, ph, within in m["at_onset"]:
                for k in ((cc, aqm), (cc, "all")):
                    on[k]["onsets"] += 1
                    on[k]["at:" + (lab or "none")] += 1
                    for x in within:
                        on[k]["within:" + x] += 1
        for s, c in r["mask_check"].items():
            chk["flows"] += 1
            chk["union_ok"] += bool(c.get("union_matches"))
            chk["no_dump"] += "error" in c
    L.append(f"Check: per-tick union of the four labels equals the tick file's masked column on {chk['union_ok']} of "
             f"{chk['flows']} flows ({chk['no_dump']} without a dump).\n")
    L.append("## Mask activity: share of ticks (after warm-up) by label and BBR phase at the tick\n")
    L.append("| CC | AQM | ticks | label | phase | share of ticks |")
    L.append("|---" * 6 + "|")
    for k in sorted(act):
        tot = sum(act[k].values())
        for (lab, ph), c in sorted(act[k].items(), key=lambda z: -z[1]):
            if c / tot >= 0.0005:
                L.append(f"| {k[0]} | {k[1]} | {tot} | {lab} | {ph} | {c / tot:.4f} |")
    L.append("")
    L.append("## At GT-L onsets: label at the onset tick and any label within the first 1 s\n")
    L.append("| CC | AQM | onsets | none at onset | startup / probe_rtt / post_probe_rtt / relay_saturated at onset | any "
             "startup / probe_rtt / post_probe_rtt / relay_saturated within 1 s |")
    L.append("|---" * 6 + "|")
    for k in sorted(on):
        o = on[k]
        n = o["onsets"]
        ms = ("startup", "probe_rtt", "post_probe_rtt", "relay_saturated")
        L.append(f"| {k[0]} | {k[1]} | {n} | {o['at:none'] / n:.4f} | " + " / ".join(f"{o['at:' + m] / n:.4f}" for m in ms)
                 + " | " + " / ".join(f"{o['within:' + m] / n:.4f}" for m in ms) + " |")
    L.append("")
    dets = ["v2-owd", "mask-off:startup", "mask-off:probe_rtt", "mask-off:post_probe_rtt", "mask-off:relay_saturated",
            "no-masks@G", "abl:no-masks"]
    L.append("## Scores with and without masks (frozen G_ref; abl:no-masks = R2's refitted G_ref)\n")
    for g in ["all"] + groups_like("AQM x CC "):
        L += [f"### {g}\n"] + tbl(dets, g) + [""]
    (HERE / "item6-masks.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:50]))


# ---------------------------------------------------------------------------------------------------------- item 9

def item9():
    L = header("Item 9: sym-cap, detector part (2026-11-21; v2-owd with cap = 0.75 G_ref instead of 2 G_ref)",
               "Variant: scripts/shadow_v2_step3.py with the one cap line changed, loaded as a separate module (the "
               "frozen file is untouched; frozen fit tables copied in).")
    nd = Counter()
    ex = []
    for r in rows():
        for s, v in r["symcap_diff"].items():
            nf, ns = len(v["frozen_only"]), len(v["symcap_only"])
            nd["flows"] += 1
            nd["flows_diff"] += bool(nf or ns)
            nd["frozen_only"] += nf
            nd["symcap_only"] += ns
            nd["frozen_starts"] += len(r["spans"]["v2-owd"].get(s, []))
            if (nf or ns) and len(ex) < 12:
                ex.append((r["run"], s, v["frozen_only"][:4], v["symcap_only"][:4]))
    L.append(f"## Onset identity\n\nAlarm starts tick for tick: {nd['flows_diff']} of {nd['flows']} flows differ; "
             f"{nd['frozen_only']} frozen starts have no identical sym-cap start, {nd['symcap_only']} sym-cap starts "
             f"have no identical frozen start (frozen starts in all: {nd['frozen_starts']}). Examples (run, flow, frozen "
             "only, sym-cap only):\n")
    for e in ex:
        L.append(f"- {e[0]} {e[1]}: {e[2]} / {e[3]}")
    L.append("")
    sx = json.loads((HERE / "symx.json").read_text())
    L.append("## Alarm ends, flapping and calm time (GT-L view)\n")
    L.append("End = end of the last alarm overlapping a GT-L episode - the episode end (episodes with an overlapping "
             "alarm); alarms per episode = alarm spans overlapping one GT-L episode (mean; share > 1 = flapping); calm in "
             "alarm = share of CLEAR time inside an alarm span.\n")
    L.append("| group | detector | GT-L episodes | end p50 / p90 ms | alarms per episode mean, share > 1 | calm in alarm |")
    L.append("|---" * 6 + "|")
    for g in sorted(sx.get("v2-owd", {}), key=lambda z: (z != "all", z)):
        for det in ("v2-owd", "sym-cap"):
            m = sx[det][g]
            L.append(f"| {g} | {det} | {m['n_ep']} | {T.fmt(m['end_p50'], ms=True)} / {T.fmt(m['end_p90'], ms=True)} | "
                     f"{T.fmt(m['flap_mean'], 2)}, {T.fmt(m['flap_gt1'])} | {T.fmt(m['calm_in_alarm'], 4)} |")
    L.append("")
    for g in ["all"] + groups_like("AQM ") + groups_like("campaign "):
        if g.startswith("AQM x CC"):
            continue
        L += [f"### {g}\n"] + tbl(["v2-owd", "sym-cap"], g) + [""]
    (HERE / "item9-symcap-detector.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:40]))


if __name__ == "__main__":
    {"item4": item4, "item5": item5, "item6": item6, "item9": item9}[sys.argv[1]]()

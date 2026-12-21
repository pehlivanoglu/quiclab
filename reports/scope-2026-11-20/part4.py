#!/usr/bin/env python3
"""Part 4 (user 2026-11-20): out-of-scope appendix, FB-LOAD by level and FB-CROSS by cross level (K3 L1 fbload, L2
fbcross; the L2 x80 codel r2 re-run next to its original). Video quality numbers, from the client and publisher logs
(read-only; nothing in a run folder is written).

    part4.py   -> part4.md

Windows: the run's planned episodes (v3-stimuli.csv, one window per episode = the union of its rows), labelled by the
episode's u (FB-LOAD) or by the cell's cross level x (FB-CROSS); "calm" = after the warm-up and outside every episode
window plus 5 s. Per client and window (clients without a log are left out):
  video throughput share = bytes of frames RECEIVED (client frames.csv, by receive time) in the window x 8 / window
      length / the client's rendition rate (topology rate_kbps);
  frames within 600 ms = frames SENT in the window (publisher frames.csv, by send time) that the client received with
      late_us <= 0 (on time for its 600 ms playout buffer); frames never received count as not on time;
  frames dropped at the sender = publisher drops (drops.csv) in the window / (drops + frames sent); dropped frames
      are not in "frames sent", so the on-time share is over the frames the sender sent;
  a client whose connection ended early (disconnect rows) is counted only up to that time;
  time to first late frame = from the episode start to the receive time of the first frame sent in the episode with
      late_us > 0 (none: not counted; share of client-episodes with one given);
  time to first sender drop = from the episode start to the first publisher drop (drops.csv) of that client in the
      episode (none: not counted, share given).
Pooled per level over runs and clients: throughput share and on-time share as mean over client-windows; times p50 /
p90. Disconnects: reports/disconnect-2026-11-20/rows.jsonl (and a scan of the re-run).
"""

from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import yaml
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # reports/ (runpath)
from runpath import campaign_dir, resolve, run_dir  # noqa: E402,F401  (quiclab first, then the external disk)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "reports" / "disconnect-2026-11-20")]
import det_eval as d  # noqa: E402

K3 = campaign_dir("2026-11-16_0105_v4-K3")
RR = campaign_dir("2026-11-19_2030_v4-rerun")
CALM_TAIL = 5.0


def episodes(rd):
    rows = list(csv.DictReader(open(rd / "v3-stimuli.csv")))
    eps = {}
    for x in rows:
        k = x["cell"].split()[0]
        a, b = float(x["start"]), float(x["end"])
        lo, hi, u = eps.get(k, (a, b, x["u_nominal"]))
        eps[k] = (min(lo, a), max(hi, b), u)
    return sorted(eps.values())


def run_stats(rd, level_of, gone=None):
    run = d.Run(rd)
    topo = yaml.safe_load((rd / "topology.yaml").read_text())
    rate = {s: float(v["rate_kbps"]) * 1e3 for s, v in topo["subscribers"].items()}
    eps = episodes(rd)
    T = float(run.duration)
    out = []
    for s in run.subs:
        if s == "sub-ctrl":
            continue
        cf, pf, df = rd / "clients" / f"{s}-frames.csv", rd / "publishers" / "pub" / f"{s}-frames.csv", \
            rd / "publishers" / "pub" / f"{s}-drops.csv"
        if not cf.exists() or not pf.exists():
            continue
        rec = list(csv.DictReader(open(cf)))
        sent = list(csv.DictReader(open(pf)))
        drops = list(csv.DictReader(open(df))) if df.exists() else []
        late = {int(x["index"]): int(x["late_us"]) for x in rec}
        rt = np.array([run.t_unix_us(float(x["recv_us"])) for x in rec])
        rsz = np.array([int(x["size"]) for x in rec])
        rlate = np.array([int(x["late_us"]) for x in rec])
        sidx = np.array([int(x["index"]) for x in sent])
        st = np.array([run.t_unix_us(float(x["send_us"])) for x in sent])
        dt = np.array([run.t_unix_us(float(x["t_us"])) for x in drops]) if drops else np.array([])
        ontime = np.array([late.get(int(i), 1) <= 0 for i in sidx])

        g = (gone or {}).get(s)

        def win(lo, hi, lab, start=None):
            if g is not None:
                if lo >= g:
                    return
                hi = min(hi, g)
            m_r = (rt >= lo) & (rt < hi)
            m_s = (st >= lo) & (st < hi)
            thr = rsz[m_r].sum() * 8 / max(hi - lo, 1e-9) / rate[s]
            on = ontime[m_s].mean() if m_s.any() else np.nan
            fl = fd = None
            if start is not None:
                lm = m_s & ~ontime
                if lm.any():
                    first_idx = sidx[lm][0]
                    k = next((j for j, x in enumerate(rec) if int(x["index"]) == first_idx), None)
                    fl = (rt[k] - start) if k is not None else (st[lm][0] - start)
                dd = dt[(dt >= lo) & (dt < hi)] if len(dt) else dt
                if len(dd):
                    fd = dd[0] - start
            nd = int(((dt >= lo) & (dt < hi)).sum()) if len(dt) else 0
            ds = nd / (nd + int(m_s.sum())) if nd + m_s.sum() else np.nan
            out.append({"run": rd.name, "client": s, "level": lab, "thr": thr, "on": on, "drop": ds, "first_late": fl,
                        "first_drop": fd, "len": hi - lo})
        for a, b, u in eps:
            win(a, b, level_of(u), start=a)
        calm = [(d.WARMUP_S, T)]
        for a, b, _ in eps:
            nxt = []
            for lo, hi in calm:
                if b + CALM_TAIL <= lo or a >= hi:
                    nxt.append((lo, hi))
                    continue
                if lo < a:
                    nxt.append((lo, a))
                if b + CALM_TAIL < hi:
                    nxt.append((b + CALM_TAIL, hi))
            calm = nxt
        for lo, hi in calm:
            if hi - lo >= 5:
                win(lo, hi, "calm")
    return out


def summary(X):
    thr = [x["thr"] for x in X]
    on = [x["on"] for x in X if np.isfinite(x["on"])]
    dr = [x["drop"] for x in X if np.isfinite(x["drop"])]
    ep = [x for x in X if x["level"] != "calm"]
    fl = [x["first_late"] for x in ep if x["first_late"] is not None]
    fd = [x["first_drop"] for x in ep if x["first_drop"] is not None]
    q = lambda a: "-" if not a else f"{np.percentile(a, 50):.1f} / {np.percentile(a, 90):.1f}"  # noqa: E731
    return (f"{np.mean(thr):.3f}" if thr else "-", f"{np.mean(dr):.3f}" if dr else "-",
            f"{np.mean(on):.3f}" if on else "-", q(fl),
            f"{len(fl) / len(ep):.2f}" if ep else "-", q(fd), f"{len(fd) / len(ep):.2f}" if ep else "-")


def main():
    import disconnect as D
    dis = {}
    for x in (ROOT / "reports" / "disconnect-2026-11-20" / "rows.jsonl").read_text().splitlines():
        j = json.loads(x)
        dis[(j.get("short"), j["run"])] = j
    blocks = [("FB-LOAD (L1 fbload, 16 clients, 4 leaves at once, d 30 s)", sorted(K3.glob("v4-L1-fbload-def-*-r*")),
               lambda u: f"u {u}"),
              ("FB-CROSS (L2 fbcross, cross level x)", sorted(K3.glob("v4-L2-fbcross-*-r*")) + [RR / "v4-L2-fbcross-x80-codel-r2"],
               None)]
    L = ["# Part 4: out-of-scope appendix, FB-LOAD by level and FB-CROSS (POST-HOC scope v3; video quality from the "
         "logs)\n", __doc__.split("\n\n", 2)[2].strip().replace("\n", " ") + "\n"]
    for title, runs, lev in blocks:
        rows = []
        for rd in runs:
            if not (rd / "v3-checks.json").exists():
                continue
            x = rd.name.split("-")[3]
            tag = " (re-run)" if rd.parent == RR else ""
            f = lev or (lambda u, x=x: f"{x}")
            key = ("rerun" if rd.parent == RR else "K3", rd.name)
            gone = {e["client"]: e["t_s"] for e in (dis.get(key) or {}).get("early", [])}
            for r in run_stats(rd, f, gone):
                r["aqm"] = rd.name.split("-")[4]
                r["run"] = rd.name + tag
                rows.append(r)
        L.append(f"## {title}\n")
        L.append("| level | AQM | runs | client-windows | video throughput share | frames dropped at the sender | frames sent "
                 "within 600 ms | first late frame "
                 "s p50 / p90 | episodes with a late frame | first sender drop s p50 / p90 | episodes with a drop |")
        L.append("|---" * 11 + "|")
        levels = sorted({r["level"] for r in rows}, key=lambda s: (s != "calm", s))
        for lv in levels:
            for aqm in sorted({r["aqm"] for r in rows}) + ["all"]:
                X = [r for r in rows if r["level"] == lv and (aqm == "all" or r["aqm"] == aqm)]
                if not X:
                    continue
                s = summary(X)
                L.append(f"| {lv} | {aqm} | {len({r['run'] for r in X})} | {len(X)} | " + " | ".join(s) + " |")
        L.append("")
        L.append("Client disconnects (standing rule):\n")
        L.append("| run | clients ended early (of n) | client: run time s, reason, reconnected, absent share |")
        L.append("|---|---|---|")
        for rd in runs:
            key = ("rerun" if rd.parent == RR else "K3", rd.name)
            j = dis.get(key) or D.scan(rd)
            e = j.get("early", [])
            L.append(f"| {rd.name}{' (re-run)' if rd.parent == RR else ''} | {len(e)} of {j.get('n_clients', '-')} | " +
                     ("; ".join(f"{x['client']}: {x['t_s']}, {' / '.join(x['reason'])}, "
                                f"{'yes' if x['reconnected'] else 'no'}, {x['absent_share']}" for x in e) or "-") + " |")
        L.append("")
    (HERE / "part4.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:40]))
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Sender backlog at the alarm start, K5 runs and their references (user 2026-11-22, verification item 1).
Read-only; runs found by the lookup rule (reports/runpath.py: quiclab first, then the external disk).

    queue_at_alarm.py [--jobs N]   -> rows.jsonl, queue.md

For every alarm start t of the frozen v2-owd (alarm_spans of reports/k5-contrib-2026-11-19 rows; re-runs replace
their originals) of a video client: the client's last ACK row at or before t in publishers/pub/<sub>-acks.csv;
stream_buffer_bytes (bytes written to the QUIC stream but not yet sent: the sender backlog beyond what is in flight;
FLAG: the application frame queue of K5 is not logged per ACK) and inflight_bytes. Shares of alarm starts with
stream_buffer_bytes == 0, and quantiles, by controller, AQM and send-queue limit; first alarm of each episode only.
"""
import json
import sys
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / "reports"), str(ROOT / "scripts")]
K5 = ROOT / "reports" / "k5-contrib-2026-11-19"


def rows():
    R = {}
    for f in ("ref/rows.jsonl", "k5/rows.jsonl", "k5rerun/rows.jsonl"):     # later files replace earlier ones
        for x in (K5 / f).read_text().splitlines():
            if x.strip():
                r = json.loads(x)
                R[r["run"]] = r
    return list(R.values())


def part(r):
    import det_eval as d
    from runpath import run_dir
    out = []
    try:
        run = d.Run(run_dir(r["campaign"], r["run"]))
    except Exception as e:  # noqa: BLE001
        return [{"run": r["run"], "error": repr(e)}]
    for c, spans in r["alarm_spans"].items():
        if c == "sub-ctrl" or not spans:
            continue
        try:
            a = pd.read_csv(run.sender_file(c, "acks"), usecols=["mono_us", "stream_buffer_bytes", "inflight_bytes"])
        except Exception as e:  # noqa: BLE001
            out.append({"run": r["run"], "client": c, "error": repr(e)})
            continue
        t = (a["mono_us"].to_numpy() * 1000 - run.epoch_mono_ns) / 1e9
        sb, inf = a["stream_buffer_bytes"].to_numpy(), a["inflight_bytes"].to_numpy()
        for s0, _ in spans:
            i = np.searchsorted(t, s0, side="right") - 1
            if i < 0:
                continue
            out.append({"run": r["run"], "client": c, "cc": r.get("cc") or "bbr", "aqm": r["aqm"],
                        "limit": r.get("send_buffer_ms"), "adapt": r.get("adapt"), "t": s0,
                        "stream_buffer": float(sb[i]), "inflight": float(inf[i])})
    return out


def main(jobs):
    R = rows()
    with Pool(jobs) as p, (HERE / "rows.jsonl").open("w") as fh:
        for res in p.imap_unordered(part, R):
            for x in res:
                fh.write(json.dumps(x) + "\n")
    report()


def report():
    X = [json.loads(x) for x in (HERE / "rows.jsonl").read_text().splitlines() if x.strip()]
    err = [x for x in X if "error" in x]
    X = [x for x in X if "error" not in x]
    L = ["# Sender backlog at the alarm start, K5 and references (2026-11-22)\n", __doc__.split("\n\n", 2)[2].strip() + "\n",
         f"Alarm starts: {len(X)} from {len({x['run'] for x in X})} runs; read errors: {len(err)}.\n",
         "| CC | AQM | send-queue limit ms | adaptation | runs | alarm starts | stream buffer == 0 | stream buffer p50 / p90 B | inflight p50 B |",
         "|---|---|---|---|---|---|---|---|---|"]
    g = defaultdict(list)
    for x in X:
        g[(x["cc"], x["aqm"], x["limit"], x["adapt"])].append(x)
        g[(x["cc"], "all", "all", "all")].append(x)
    for k in sorted(g, key=lambda z: tuple(str(v) for v in z)):
        v = g[k]
        sb = np.array([x["stream_buffer"] for x in v])
        L.append(f"| {k[0]} | {k[1]} | {k[2]} | {k[3]} | {len({x['run'] for x in v})} | {len(v)} | {np.mean(sb == 0):.3f} | "
                 f"{np.percentile(sb, 50):.0f} / {np.percentile(sb, 90):.0f} | {np.median([x['inflight'] for x in v]):.0f} |")
    (HERE / "queue.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[-12:]))


if __name__ == "__main__":
    a = sys.argv[1:]
    main(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)

#!/usr/bin/env python3
"""Spread of an event's clients on their alarm times ('arr') next to the spread on their onsets, n = 6 event lists,
emulation pooled 184. Reading only: the cached n = 6 events (D4/build-n6.jsonl pickles) hold no per-client times, so the
events are rebuilt here from D4/rows.jsonl (per client at G = 72: alarm, end, onset; 3 decimals) by the rules of the
event builder, and checked against the cached events (t0, close, client count) before use:
  onsets with alarm >= det_eval.WARMUP_S (grouping_adapter.py:320-322), sub-ctrl and clients without ACK log out
  (npr0b.py:153, :159-161); duplicates of (client, t_onset) dropped (corr.py dedup, variant 'a'); t = t_onset - half,
  half = min RTT / 2 with min RTT = the running minimum of acks.csv min_rtt_us at the alarm time of the client's LAST
  onset (npr0b.py:145-148 keeps the last meta record per client; grouping_adapter.py:283-298); events by corr.form_gapx
  (gap 0.5 s, cap 1.5 s). Run folders read only (acks.csv), folder state not changed (no write).

    arrspread.py  -> printed table, S2E/arrspread.json
"""
import json
import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "S2B")]
import s2b  # noqa: E402  (paths)
import det_eval as d  # noqa: E402
from runpath import resolve  # noqa: E402

G, CAP = 0.5, 1.5
TOL = 2e-3


def form(ons):
    ev, cur, last = [], None, None
    for o in ons:
        if cur is not None and o["t"] <= last + G and o["t"] <= cur["t0"] + CAP and o["flow"] not in cur["m"]:
            cur["m"][o["flow"]] = o
            last = o["t"]
            continue
        if cur is not None:
            cur["close"] = min(last + G, cur["t0"] + CAP)
            ev.append(cur)
        cur, last = {"t0": o["t"], "m": {o["flow"]: o}}, o["t"]
    if cur is not None:
        cur["close"] = min(last + G, cur["t0"] + CAP)
        ev.append(cur)
    return ev


def one(run_name, path, spans, cached):
    rd = resolve(path)
    run = d.Run(rd)
    clients = [s for s in run.subs if s != "sub-ctrl" and run.sender_file(s, "acks").exists()]
    onsets = []
    for s in run.subs:
        for a, b, o in spans.get(s, []):
            if a >= d.WARMUP_S:
                onsets.append({"flow": s, "t_arrival": a, "t_onset": o, "end": b})
    seen, ded = set(), []
    for o in onsets:
        k = (o["flow"], round(o["t_onset"], 9))
        if k not in seen:
            seen.add(k)
            ded.append(o)
    half = {}
    for s in clients:
        a = pd.read_csv(run.sender_file(s, "acks"), usecols=["mono_us", "min_rtt_us"]).dropna()
        t = run.t_mono_us(a.mono_us.values)
        idx = np.argsort(t, kind="stable")
        ts, v = t[idx], np.minimum.accumulate(a.min_rtt_us.values[idx].astype(float)) / 1e6
        mine = [o for o in ded if o["flow"] == s]
        tl = mine[-1]["t_arrival"] if mine else None
        m = float(v[max(int(np.searchsorted(ts, tl, side="right")) - 1, 0)]) if tl is not None else float(v[0])
        half[s] = m / 2
    ons = sorted(({"flow": o["flow"], "t": o["t_onset"] - half[o["flow"]], "arr": o["t_arrival"]}
                  for o in ded if o["flow"] in half), key=lambda o: (o["t"], o["flow"]))
    ev = form(ons)
    ok = len(ev) == len(cached) and all(abs(e["t0"] - c[0]) <= TOL and abs(e["close"] - c[1]) <= TOL and len(e["m"]) == c[2]
                                        for e, c in zip(ev, cached))
    return ok, len(ev), len(cached), [(max(o["arr"] for o in e["m"].values()) - min(o["arr"] for o in e["m"].values()),
                                      max(o["t"] for o in e["m"].values()) - min(o["t"] for o in e["m"].values()))
                                     for e in ev if len(e["m"]) >= 2]


def main():
    rem = s2b.removed()
    paths = s2b.emu_paths()
    rows = {}
    for x in open(P1 / "D4" / "rows.jsonl"):
        r = json.loads(x)
        rows[r["run"]] = r["spans"]["v3-n6"]
    good, bad, missing, arr, ons_sp = 0, [], [], [], []
    for x in open(P1 / "D4" / "build-n6.jsonl"):
        m = json.loads(x)
        p, sset = paths[m["run"]]
        if m["run"] in rem or sset not in ("emulation", "emulation, held-out"):
            continue
        name = m["run"].split("-", 2)[2] if m["run"].startswith("HO-") else m["run"]
        if name not in rows:
            missing.append(m["run"])
            continue
        cached = pickle.loads(Path(m["cache"]).read_bytes())["events"]
        ok, n, nc, sp = one(m["run"], p, rows[name], cached)
        if ok:
            good += 1
            arr += [a for a, _ in sp]
            ons_sp += [b for _, b in sp]
        else:
            bad.append((m["run"], n, nc))
    q = lambda v: f"{np.percentile(v, 50):.3f} / {np.percentile(v, 90):.3f}"  # noqa: E731
    res = {"runs_rebuilt_equal": good, "runs_differ": bad, "runs_without_spans": missing, "events_ge2": len(arr),
           "arr_p50_p90": [float(np.percentile(arr, 50)), float(np.percentile(arr, 90))] if arr else None,
           "onset_p50_p90": [float(np.percentile(ons_sp, 50)), float(np.percentile(ons_sp, 90))] if ons_sp else None}
    (HERE / "arrspread.json").write_text(json.dumps(res, indent=1))
    print(f"runs rebuilt equal {good}, differ {len(bad)} {bad[:5]}, no spans {len(missing)} {missing[:5]}")
    if arr:
        print(f"events >= 2 clients {len(arr)}: alarm-time spread p50 / p90 {q(arr)} s; onset spread (same events) {q(ons_sp)} s")


if __name__ == "__main__":
    main()

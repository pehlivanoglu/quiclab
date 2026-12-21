#!/usr/bin/env python3
"""GCC overuse spans timed when the SENDER can know them (user 2026-12-01). Reading only on run folders.

The current D2-gcc spans (reports/detector-r2-2026-11-16/r2.py:213-220) feed gcc.detect with (send, send + owd, 1200)
per ACK row and keep the trendline's time stamps, which are the packet's arrival at the CLIENT (checked: stored span
starts equal a client-arrival time within 0.05 ms). A sender-side detector learns that arrival only when the ACK
reaches the sender (acks.csv mono_us), 10-75 ms later depending on the path. Here the same gcc.detect runs on the same
packets in the same order; only the time of every update is replaced by the ACK arrival of the packet that produced
it, made non-decreasing along the arrival order (an update cannot be known before every earlier-arriving packet's ACK
has reached the sender). Spans = gcc.episodes on those times (open end = run duration, as before).

    gccack.py [--jobs J] [--only N] [--group-ms G]   -> analysis-cache/paper-v1-2026-11-27/gccack/spans.jsonl
                                     (G != 5: gccack<G>/spans.jsonl; G = send-time group length, 33 = one frame)
                                          {"campaign", "run", "spans": {"D2-gcc": {flow: [[start, end], ...]}}, "shift_ms"}
"""
import csv
import json
import math
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import cfgscore as C  # noqa: E402

GROUP_MS = 5.0                                      # libwebrtc kSendTimeGroupLength; --group-ms 33 = one frame interval
OUT = C.CR / "gccack" / "spans.jsonl"


def _one(it):
    import det_eval as d
    import gcc
    import k5_contrib as K
    import pandas as pd
    rd = C.rpath(it["rel"])
    before = K.folder_state(rd)
    run = d.Run(rd)
    dur = run.duration
    sp, shift = {}, {}
    for s in run.subs:
        a = pd.read_csv(run.sender_file(s, "acks"), usecols=["mono_us", "sent_mono_us", "owd_us"]).dropna()
        a = a[(a.owd_us > 0) & (a.sent_mono_us > 0)].drop_duplicates("sent_mono_us")
        send = a.sent_mono_us.to_numpy() / 1000
        arr = (a.sent_mono_us.to_numpy() + a.owd_us.to_numpy()) / 1000
        ackin = a.mono_us.to_numpy() / 1000
        order = np.lexsort((send, arr))                 # gcc.detect's own processing order (arrival, then send)
        known = np.maximum.accumulate(ackin[order])     # time the sender knows every packet up to this one
        arr_sorted = arr[order]
        st = gcc.detect([(x, y, 1200) for x, y in zip(send, arr)], group_ms=GROUP_MS)
        # each update carries the arrival time of the packet that produced it; map to the ACK-known time
        idx = np.searchsorted(arr_sorted, np.array([t for t, _ in st]), side="right") - 1
        idx = np.clip(idx, 0, len(arr_sorted) - 1)
        st2 = [(float(known[i]), state) for i, (_t, state) in zip(idx, st)]
        ep = gcc.episodes(st2)
        fin = lambda x: round(dur if x == math.inf else run.t_mono_us(x * 1000), 4)  # noqa: E731
        sp[s] = [[fin(x), fin(y)] for x, y in ep]
        shift[s] = float(np.median(known[idx] - arr_sorted[idx])) if len(idx) else None
    if K.folder_state(rd) != before:
        raise RuntimeError("run folder changed")
    return {"campaign": it["campaign"], "run": it["run"], "spans": {"D2-gcc": sp}, "shift_ms": shift, "group_ms": GROUP_MS,
            "window": __import__("gcc").WINDOW}


def one_w(it):
    return C.guarded(_one, it)


def main():
    global GROUP_MS, OUT
    a = sys.argv[1:]
    win = None
    if "--window" in a:                          # libwebrtc kDefaultTrendlineWindowSize (20); set before the pool forks
        import gcc
        win = int(a[a.index("--window") + 1])
        gcc.WINDOW = win
    if "--group-ms" in a:
        GROUP_MS = float(a[a.index("--group-ms") + 1])
    if GROUP_MS != 5.0 or win is not None:
        OUT = C.CR / (f"gccack{GROUP_MS:g}" + (f"w{win}" if win is not None else "")) / "spans.jsonl"
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    only = int(a[a.index("--only") + 1]) if "--only" in a else 0
    its = [{"campaign": r["campaign"], "run": r["run"], "rel": f".runs/{r['campaign']}/{r['run']}"}
           for r in csv.DictReader(open(HERE / "lists-final.csv")) if r["D"] == "True"]
    if "--split" in a:                           # only one half of the configurations (gco.half)
        import cfg as CF
        import gco
        sp = a[a.index("--split") + 1]
        its = [i for i in its if gco.half(CF.cfg_of(i["run"])) == sp]
    if only:
        its = its[:only]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    done = {(r["campaign"], r["run"]) for r in C.jl(OUT) if "error" not in r} if OUT.exists() else set()
    if OUT.exists():
        good = [x for x in OUT.read_text().splitlines() if x.strip() and '"error"' not in x[:300]]
        OUT.write_text("".join(x + "\n" for x in good))
    todo = [i for i in its if (i["campaign"], i["run"]) not in done]
    print(f"{time.strftime('%T')} gccack: {len(todo)} to do ({len(its) - len(todo)} done)", flush=True)
    with Pool(jobs, maxtasksperchild=20) as p, OUT.open("a") as fh:
        for n, r in enumerate(p.imap_unordered(one_w, todo), 1):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            if "error" in r or n % 100 == 0 or n == len(todo):
                print(f"{time.strftime('%T')}   {n}/{len(todo)} {r['run']} {r.get('error', '')[:150]}", flush=True)


if __name__ == "__main__":
    main()

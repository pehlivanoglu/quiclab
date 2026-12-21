#!/usr/bin/env python3
"""Causal back-dated onset for every GCC overuse start (user 2026-12-02; grouping experiment "onset pulled back").

Same GCC run as R/gccack.py (33 ms send-time groups, trendline window 6, every update timed at the ACK's arrival at the
sender). Rule: when GCC enters "overusing" at update u (known at T_s), the onset is the time at which the OLDEST point of
the trendline's regression window (update u - 5, window 6) became known: the start of the data whose slope crossed the
threshold. Past data only (causal). A first rule, the minimum of the smoothed accumulated delay within the last 0.5 s,
was dropped after a test: its median back-dating was 460 ms (the edge of the 0.5 s window), i.e. it picked noise.
The alarm itself (start = T_s, confirmation, hold, clearing) is not changed; only the onset used to form grouping events.

    gccack_onset.py [--jobs J] [--only N]  -> analysis-cache/paper-v1-2026-11-27/gccack33w6/onsets.jsonl
        {"campaign", "run", "onsets": {flow: [[start, onset], ...]}, "spans_equal": bool}
The spans are recomputed and compared with gccack33w6/spans.jsonl (spans_equal).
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

GROUP_MS = 33.0
WINDOW = int(sys.argv[sys.argv.index("--window") + 1]) if "--window" in sys.argv else 6   # trendline window (groups)
SPANS = C.CR / f"gccack33w{WINDOW}" / "spans.jsonl"
OUT = C.CR / f"gccack33w{WINDOW}" / "onsets.jsonl"
_EXIST = {}


def _init():
    import gcc
    gcc.WINDOW = WINDOW
    for r in C.jl(SPANS):
        if "error" not in r:
            _EXIST[(r["campaign"], r["run"])] = r["spans"]["D2-gcc"]


def detect_trace(packets):
    """gcc.detect with the smoothed accumulated delay recorded at every update (same code path, nothing else changed)"""
    import gcc
    ia, tl = gcc.InterArrivalDelta(GROUP_MS), gcc.TrendlineEstimator()
    last, out, sm = None, [], []
    for send, arr, size in sorted(packets, key=lambda p: (p[1], p[0])):
        if last is not None and arr - last > gcc.STREAM_TIMEOUT_MS:
            ia, tl = gcc.InterArrivalDelta(GROUP_MS), gcc.TrendlineEstimator()
        last = arr
        d = ia.compute(send, arr, arr, int(size))
        if d is not None:
            out.append((arr, tl.update(d[1], d[0], arr)))
            sm.append(tl.smoothed)
    return out, sm


def _one(it):
    import det_eval as d
    import gcc
    import k5_contrib as K
    import pandas as pd
    rd = C.rpath(it["rel"])
    before = K.folder_state(rd)
    run = d.Run(rd)
    dur = run.duration
    fin = lambda x: round(dur if x == math.inf else run.t_mono_us(x * 1000), 4)  # noqa: E731
    on, same = {}, True
    exist = _EXIST.get((it["campaign"], it["run"]), {})
    for s in run.subs:
        a = pd.read_csv(run.sender_file(s, "acks"), usecols=["mono_us", "sent_mono_us", "owd_us"]).dropna()
        a = a[(a.owd_us > 0) & (a.sent_mono_us > 0)].drop_duplicates("sent_mono_us")
        send = a.sent_mono_us.to_numpy() / 1000
        arr = (a.sent_mono_us.to_numpy() + a.owd_us.to_numpy()) / 1000
        ackin = a.mono_us.to_numpy() / 1000
        order = np.lexsort((send, arr))
        known = np.maximum.accumulate(ackin[order])
        arr_sorted = arr[order]
        st, sm = detect_trace([(x, y, 1200) for x, y in zip(send, arr)])
        idx = np.clip(np.searchsorted(arr_sorted, np.array([t for t, _ in st]), side="right") - 1, 0, len(arr_sorted) - 1)
        tk = np.array([float(known[i]) for i in idx])                    # update times known at the sender (ms)
        sm = np.array(sm)
        states = [x for _t, x in st]
        eps, start = [], None
        for u, (t, sstate) in enumerate(zip(tk, states)):
            if sstate == "overusing" and start is None:
                start = u
            elif sstate != "overusing" and start is not None:
                eps.append((start, u))
                start = None
        if start is not None:
            eps.append((start, None))
        rows, spans = [], []
        for u0, u1 in eps:
            ts = tk[u0]
            j = max(0, u0 - (WINDOW - 1))                                  # oldest point of the regression window
            rows.append([fin(ts), fin(float(tk[j]))])
            spans.append([fin(ts), fin(math.inf if u1 is None else tk[u1])])
        on[s] = rows
        if exist.get(s) is not None and [list(x) for x in exist[s]] != spans:
            same = False
    if K.folder_state(rd) != before:
        raise RuntimeError("run folder changed")
    return {"campaign": it["campaign"], "run": it["run"], "onsets": on, "spans_equal": same}


def one_w(it):
    return C.guarded(_one, it)


def main():
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    only = int(a[a.index("--only") + 1]) if "--only" in a else 0
    its = [{"campaign": r["campaign"], "run": r["run"], "rel": f".runs/{r['campaign']}/{r['run']}"}
           for r in csv.DictReader(open(HERE / "lists-final.csv")) if r["D"] == "True"]
    if only:
        its = its[:only]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    done = {(r["campaign"], r["run"]) for r in C.jl(OUT) if "error" not in r} if OUT.exists() else set()
    if OUT.exists():
        good = [x for x in OUT.read_text().splitlines() if x.strip() and '"error"' not in x[:300]]
        OUT.write_text("".join(x + "\n" for x in good))
    todo = [i for i in its if (i["campaign"], i["run"]) not in done]
    print(f"{time.strftime('%T')} gccack_onset: {len(todo)} to do ({len(its) - len(todo)} done)", flush=True)
    with Pool(jobs, initializer=_init, maxtasksperchild=20) as p, OUT.open("a") as fh:
        for n, r in enumerate(p.imap_unordered(one_w, todo), 1):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            if "error" in r or n % 100 == 0 or n == len(todo):
                print(f"{time.strftime('%T')}   {n}/{len(todo)} {r['run']} {r.get('error', '')[:150]}", flush=True)


if __name__ == "__main__":
    main()

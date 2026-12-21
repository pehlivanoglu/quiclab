#!/usr/bin/env python3
"""qdelay.py with the frozen detector's F1 as the delay input (user 2026-11-22, item A). qdelay.py is not changed:
this wrapper replaces qdelay.client_ticks by the detector's F1 (nprc/f1input.py; exact match to the frozen tick
files) and writes into this folder. send = F1 re-indexed by the send tick of each ACK tick's minimum; ack = F1 by ACK
tick as the detector has it. Everything else (episodes, classes, group components, slopes) is qdelay.py's.

    qdelay_f1.py measure [--jobs 2] [--resume]  -> f1/rows.jsonl + f1/measure.log
    qdelay_f1.py report                          -> f1/qdelay-tables.md
"""
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE.parent), str(ROOT / "reports" / "npr-2026-11-17" / "incr" / "nprc"), str(ROOT / "scripts")]
import qdelay as Q  # noqa: E402
import f1input  # noqa: E402


def client_ticks_f1(run, sid, nt):
    import shadow_v2_step1 as s1
    T = s1.tick_s(run)
    r = f1input.f1_series(run, sid, T)
    if r is None:
        return None
    F1, sk, n = r
    send = np.full(nt, np.inf)
    ok = ~np.isnan(F1) & (sk >= 0) & (sk < nt)
    np.minimum.at(send, sk[ok], F1[ok])
    send[np.isinf(send)] = np.nan
    ack = np.full(nt, np.nan)
    m = min(nt, n)
    ack[:m] = F1[:m]
    return {"src": "detector F1 (OWD mode)", "send": send, "ack": ack}


Q.client_ticks = client_ticks_f1
Q.HERE = HERE
if __name__ == "__main__":
    Q.main(sys.argv[1:])

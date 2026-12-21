#!/usr/bin/env python3
"""K7 after the campaign: client-disconnect report, health table per block, runs that failed a check. The K6 script
(paper-v1-2026-11-26/K6/after.py, the simulation session's disconnect rule carried to the testbed) run unchanged on
the K7 campaign folder; its outputs go next to this file (K7/AFTER.md, K7/after.json). Read only on the run folders.

    after.py <campaign folder>
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1] / "paper-v1-2026-11-26" / "K6" / "after.py"

if __name__ == "__main__":
    g = {"__name__": "k7_after", "__file__": str(HERE / "after.py")}
    exec(compile(SRC.read_text(), str(SRC), "exec"), g)
    g["main"](sys.argv[1:])

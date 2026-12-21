#!/usr/bin/env python3
"""hard.py with the frozen detector's F1 as the delay input (user 2026-11-22, item A); hard.py is not changed.
Outputs in this folder (rows.jsonl, measure.log, tables.md)."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "f1")]
import qdelay_f1  # noqa: E402,F401  (patches qdelay.client_ticks)
import hard as H  # noqa: E402

H.HERE, H.ROWS, H.LOG = HERE, HERE / "rows.jsonl", HERE / "measure.log"
if __name__ == "__main__":
    H.main(sys.argv[1:])

#!/usr/bin/env python3
"""Rewrite the per-packet router traces of finished runs as Parquet (lossless; CSV removed only after an identical
read-back). Accepts run folders or campaign folders (every run inside).

    .venv/bin/python3 scripts/trace_compact.py .runs/<campaign>            # every run of a campaign
    .venv/bin/python3 scripts/trace_compact.py .runs/<campaign>/<run> ...  # single runs
    .venv/bin/python3 scripts/trace_compact.py --dry-run .runs/<campaign>  # list what would be converted
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from quiclab import router_trace as rt  # noqa: E402


def run_dirs(paths: list[Path]) -> list[Path]:
    out = []
    for p in paths:
        if (p / rt.TRACE_DIR).is_dir():
            out.append(p)
        else:
            out += sorted(d for d in p.iterdir() if (d / rt.TRACE_DIR).is_dir())
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+", type=Path)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    total_csv = total_pq = failed = 0
    for rd in run_dirs(a.paths):
        csvs = sorted((rd / rt.TRACE_DIR).glob("*-packets.csv"))
        if a.dry_run:
            print(f"{rd.name}: {len(csvs)} CSV, {sum(p.stat().st_size for p in csvs) / 1e6:.0f} MB")
            continue
        r = rt.compact_traces(rd)
        total_csv += r["bytes_csv"]
        total_pq += r["bytes_parquet"]
        failed += r["failed"]
        print(f"{rd.name}: {r['converted']} converted, {r['skipped']} already Parquet, {r['failed']} failed; "
              f"{r['bytes_csv'] / 1e6:.0f} -> {r['bytes_parquet'] / 1e6:.0f} MB"
              + (f"; {'; '.join(r['errors'])}" if r["errors"] else ""), flush=True)
    if not a.dry_run:
        print(f"total {total_csv / 1e9:.2f} -> {total_pq / 1e9:.2f} GB, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""FlowBot input table for one quiclab run (user go 2026-11-27; B1-flowbot.md). Read only on the run folder.

    fb_export.py <run folder> <out-prefix> [--work DIR] [--slice SECONDS]

Table [run, flow, time, owd, rtt, slr, cwnd, drop, label] on a 5 ms grid (FlowBot's t_unit, detector.py:22), one row
per subscriber and step (sub-ctrl included, exactly as the input of the three other baselines; the scoring drops it),
over the span where every client has OWD data:
  owd   oracle per-client OWD in seconds, <client>-owd.csv owd_mean_us, empty bins hold the last value;
  drop  1 if the sender declared a loss in the step (acks.csv newly_lost);
        owd and drop by the rule of scripts/sbd_baselines.flow_table (the input of the three other baselines),
        computed here client by client (no whole table in memory); checked equal to flow_table in fb_check.py;
  rtt   latest RTT sample in seconds, acks.csv rtt_us, held from the last ACK with a sample (before the first: the first);
  cwnd  bytes, acks.csv cwnd_bytes, held likewise (FlowBot's training statistics are in bytes:
        bin_cls/stat_df_bin_cls.csv cwnd median 27,124);
  slr   rolling sum of drop over 1000 samples / 1000 (FlowBot's rule, siamese/preprocess.py add_slr, win = 1000),
        over the whole run;
  label 0 (not read by the detection path).
Units as FlowBot's (seconds for owd / rtt: preprocess.convert_delay_to_s).
Output: <out-prefix>.csv.gz, or with --slice L (a multiple of 1.5 s) <out-prefix>.partK.csv.gz files covering
[t0 + kL, t0 + (k+1)L], t0 = max(0, first time) = FlowBot's window origin (one extra 5 ms sample at the end, so
FlowBot's ticks give exactly L / 1.5 windows per part, aligned with the whole run's windows: detector._set_ticks);
plus <out-prefix>.clients.
Simulation run folders keep their logs zstd-compressed: the files read here are decompressed into a mirror under
--work (outside quiclab; removed afterwards); nothing is written into the run folder.
"""
from __future__ import annotations

import gzip
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT)]
import det_eval  # noqa: E402

T_UNIT = 0.005
SLR_WIN = 1000


def _owd_series(run, pub, sid):
    df = pd.read_csv(pub / f"{sid}-owd.csv", usecols=["bin_mono_us", "owd_mean_us"])
    t = np.array([run.t_mono_us(us) for us in df.bin_mono_us.to_numpy()])
    return pd.Series(df.owd_mean_us.to_numpy(dtype=float) / 1e6, index=t)


def export(run_dir: Path):
    """(run name, clients, grid, {client: {column: array}}) without building the whole table in memory"""
    run = det_eval.Run(run_dir)
    pub = run_dir / "publishers" / run.pub
    clients = sorted(run.subs)                           # flow_table order
    start = end = None
    for sid in clients:                                  # common span (flow_table's rule)
        s = _owd_series(run, pub, sid).dropna()
        start = s.index.min() if start is None else max(start, s.index.min())
        end = s.index.max() if end is None else min(end, s.index.max())
    grid = np.round(np.arange(np.ceil(start / T_UNIT) * T_UNIT, end, T_UNIT), 6)
    cols = {}
    for sid in clients:
        held = _owd_series(run, pub, sid).dropna().sort_index()
        idx = np.searchsorted(held.index.to_numpy(), grid, side="right") - 1
        owd = held.to_numpy()[np.clip(idx, 0, None)]
        a = pd.read_csv(pub / f"{sid}-acks.csv", usecols=["mono_us", "newly_lost", "rtt_us", "cwnd_bytes"])
        ta = np.array([run.t_mono_us(us) for us in a.mono_us.to_numpy()])
        lost_t = ta[a.newly_lost.to_numpy() > 0]
        drop = np.zeros(len(grid), dtype=np.int8)
        k = np.floor((lost_t - grid[0]) / T_UNIT).astype(int)
        drop[k[(k >= 0) & (k < len(grid))]] = 1
        o = np.argsort(ta, kind="stable")
        out = {"owd": owd.astype(np.float64), "drop": drop}
        for col, v in (("rtt", a.rtt_us.to_numpy(float)[o] / 1e6), ("cwnd", a.cwnd_bytes.to_numpy(float)[o])):
            tt = ta[o]
            good = np.isfinite(v)
            tv, vv = tt[good], v[good]
            j = np.searchsorted(tv, grid, side="right") - 1
            out[col] = np.where(j >= 0, vv[np.clip(j, 0, None)], vv[0]) if len(vv) else np.full(len(grid), np.nan)
        out["slr"] = pd.Series(drop).rolling(SLR_WIN, min_periods=1).sum().to_numpy() / SLR_WIN
        cols[sid] = out
    return run_dir.name, clients, grid, cols


def write(name, clients, grid, cols, path, lo, hi):
    """rows of grid indices [lo, hi) for every client, FlowBot's column order"""
    with gzip.open(path, "wt") as fh:
        fh.write("run,flow,time,owd,rtt,slr,cwnd,drop,label\n")
        t = np.round(grid[lo:hi], 3)
        for i, sid in enumerate(clients):
            c = cols[sid]
            df = pd.DataFrame({"run": name, "flow": i, "time": t, "owd": c["owd"][lo:hi], "rtt": c["rtt"][lo:hi],
                               "slr": c["slr"][lo:hi], "cwnd": c["cwnd"][lo:hi], "drop": c["drop"][lo:hi], "label": 0})
            df.to_csv(fh, header=False, index=False)


def mirror(rd: Path, work: Path) -> Path:
    """a decompressed copy of the files export() reads (zstd -dc; plain files copied)"""
    import shutil
    import subprocess
    import yaml
    m = work / rd.name
    m.mkdir(parents=True, exist_ok=True)

    def get(rel):
        src, dst = rd / rel, m / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.exists():
            shutil.copyfile(src, dst)
        elif src.with_name(src.name + ".zst").exists():
            with dst.open("wb") as fh:
                subprocess.run(["zstd", "-dcq", str(src.with_name(src.name + ".zst"))], stdout=fh, check=True)
        else:
            raise FileNotFoundError(src)
    for rel in ("topology.yaml", "scenario.yaml", "events.csv"):
        get(rel)
    topo = yaml.safe_load((m / "topology.yaml").read_text())
    pub = next(iter(topo["publishers"]))
    for sid in topo["subscribers"]:
        for kind in ("owd", "acks"):
            get(f"publishers/{pub}/{sid}-{kind}.csv")
    return m


def main(argv):
    import shutil
    rd, prefix = Path(argv[0]), argv[1]
    work = Path(argv[argv.index("--work") + 1]) if "--work" in argv else None
    sl = float(argv[argv.index("--slice") + 1]) if "--slice" in argv else None
    src = rd
    if work is not None and not (rd / "scenario.yaml").exists():
        src = mirror(rd, work)
    try:
        name, clients, grid, cols = export(src)
    finally:
        if src != rd:
            shutil.rmtree(src, ignore_errors=True)
    Path(prefix).parent.mkdir(parents=True, exist_ok=True)
    parts = []
    if sl is None:
        p = f"{prefix}.csv.gz"
        write(name, clients, grid, cols, p, 0, len(grid))
        parts.append(p)
    else:
        assert abs(sl / 1.5 - round(sl / 1.5)) < 1e-9, "slice must be a multiple of 1.5 s"
        # FlowBot's window origin is max(0, first time) (detector._set_ticks with classify(0, ...)); parts start there
        t0 = max(0.0, float(grid[0]))
        k, lo = 0, int(np.searchsorted(grid, t0 - 1e-9))
        while lo < len(grid) - 1:
            hi = int(np.searchsorted(grid, t0 + (k + 1) * sl - 1e-9))
            p = f"{prefix}.part{k:03d}.csv.gz"
            write(name, clients, grid, cols, p, lo, min(len(grid), hi + 1))
            parts.append(p)
            k, lo = k + 1, hi
    Path(f"{prefix}.clients").write_text("\n".join(clients) + "\n")
    print(prefix, len(grid), "steps", len(clients), "clients", len(parts), "parts")
    return parts


if __name__ == "__main__":
    main(sys.argv[1:])

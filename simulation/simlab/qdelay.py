"""Per-client queueing-delay tick series of the frozen v2-owd detector, kept per stage C run (analysis session request
2026-11-22: the grouping uses each client's queueing delay over time, not only the alarm events).

    qdelay.py <run_dir> [--ticks DIR --samples DIR --episodes FILE]   -> <run_dir>/sim/qdelay-ticks.npz

Contents (np.savez_compressed, lossless for what the detector uses):
  clients      [C] str      client ids (sorted)
  T            float        tick length, s (33 ms at 30 fps); tick k covers [k T, (k+1) T) on the run clock
  F1           [C, K] f4    the detector's F1 in ms: min one-way-delay sample of the ACKs arriving in tick k minus the
                            running minimum (held for up to H_HOLD ticks without ACKs, as the detector does); NaN = none
  send_k       [C, K] i4    send-time tick index of the sample that gave F1 in tick k (the packet's send time // T);
                            -1 where F1 is NaN. Re-index F1 by send time with this column.
  no_data      [C, K] bool  the detector's no-data flag;  masked [C, K] bool  the detector's mask flag
  alarm_client [A] i4, alarm_on / alarm_off / alarm_onset [A] f8   the frozen v2-owd alarm episodes (hold on), s;
                            the same numbers as sim/episodes-v2-owd.json
Default inputs: the run's tick files and per-ACK sample dump found by frozen.py (tick cache), and the run's episodes.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import frozen  # noqa: E402

d, s1 = frozen.d, frozen.s1


def build(run: "d.Run", ticks: Path, samples: Path, episodes: dict) -> dict:
    subs = sorted(run.subs)
    T = s1.tick_s(run)
    cols = {k: [] for k in ("F1", "send_k", "no_data", "masked")}
    for s in subs:
        tk = pd.read_csv(ticks / f"{s}.csv", usecols=["t", "F1", "no_data", "masked"])
        n = len(tk)
        a = pd.read_csv(samples / f"{s}.csv", usecols=["mono_us", "sent_mono_us", "rtt_us", "min_rtt_us"])
        a = a[a["rtt_us"].notna() & (a["min_rtt_us"] > 0)]   # the samples ticks_for uses
        t_ack = (a["mono_us"].to_numpy() * 1000 - run.epoch_mono_ns) / 1e9
        t_snd = (a["sent_mono_us"].to_numpy() * 1000 - run.epoch_mono_ns) / 1e9
        edges = np.arange(n + 1) * T            # the detector's grid (ticks_for: arange(0, end + T, T))
        k = np.clip(np.searchsorted(edges, t_ack, side="right") - 1, 0, n - 1)
        df = pd.DataFrame({"k": k, "rtt": a["rtt_us"].to_numpy() / 1000, "ks": np.floor(t_snd / T)})
        best = df.loc[df.groupby("k")["rtt"].idxmin()]
        ks = pd.Series(np.nan, index=range(n))
        ks[best["k"].to_numpy()] = best["ks"].to_numpy()
        ks = ks.ffill(limit=s1.H_HOLD).to_numpy()   # held with F1 (same limit)
        f1 = tk["F1"].to_numpy(dtype=np.float32)
        cols["F1"].append(f1)
        cols["send_k"].append(np.where(np.isfinite(f1) & np.isfinite(ks), ks, -1).astype(np.int32))
        cols["no_data"].append(tk["no_data"].astype(bool).to_numpy())
        cols["masked"].append(tk["masked"].astype(bool).to_numpy())
    K = max(len(x) for x in cols["F1"])
    pad = {"F1": np.nan, "send_k": -1, "no_data": True, "masked": False}
    out = {c: np.stack([np.concatenate([x, np.full(K - len(x), pad[c], dtype=x.dtype)]) for x in v])
           for c, v in cols.items()}
    ac, on, off, onset = [], [], [], []
    for i, s in enumerate(subs):
        for e in episodes.get(s, []):
            ac.append(i), on.append(e[0]), off.append(e[1]), onset.append(e[2] if e[2] is not None else np.nan)
    out.update(clients=np.array(subs), T=np.float64(T), alarm_client=np.array(ac, dtype=np.int32),
               alarm_on=np.array(on, dtype=float), alarm_off=np.array(off, dtype=float),
               alarm_onset=np.array(onset, dtype=float))
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir", type=Path)
    ap.add_argument("--ticks", type=Path)
    ap.add_argument("--samples", type=Path)
    ap.add_argument("--episodes", type=Path)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    run = d.Run(a.run_dir)
    if a.ticks is None:
        files = frozen._tick_files(run, "OWD")
        a.ticks = next(iter(files.values())).parent
    samples = a.samples or a.ticks.parent / "v1-samples-owd"
    ep = json.loads((a.episodes or a.run_dir / "sim" / "episodes-v2-owd.json").read_text())
    out = build(run, a.ticks, samples, ep)
    dst = a.out or a.run_dir / "sim" / "qdelay-ticks.npz"
    out["packet_source"] = np.array(frozen.PACKET_SOURCE)   # sent packets for F5 (user 2026-12-01: bytes / 1200)
    np.savez_compressed(dst, **out)
    C, K = out["F1"].shape
    print(f"{a.run_dir.name}: qdelay clients {C}, ticks {K}, T {out['T']}, alarms {len(out['alarm_on'])}, "
          f"F1 finite {np.isfinite(out['F1']).mean():.3f}, {dst.stat().st_size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

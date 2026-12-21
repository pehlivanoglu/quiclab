"""FBR step B (flowbot CPU venv, python -I): FlowBot's own segment labels and triplets for one labelled part, plus the
stage-1 statistics of every segment. FlowBot's files unchanged.

    triplets_part.py <labelled.csv.gz> <cache dir> <tag> <run id (int, unique per part)> <every k> <stats.csv.gz>

- Segment labels: DataModifier.fetch_truth_for_segments (preprocess.py:773), unchanged.
- Triplets: build_triplets (preprocess.py:968), unchanged, on the segments whose index (time // 1.5) is a multiple of k
  (user decision 2026-11-29: k = 3, memory); np.random seeded (0) once per part (FlowBot leaves it unseeded).
- Stage-1 statistics on every segment with the six features the detection path computes (siamese/pipeline.py:119-126:
  owd_std, rtt_std, slr_avg, slr_std, cwnd_avg, cwnd_std); isbtnk = -1 for the label '-1', else 1 (data_bin_classifier
  _isbtnk; a flow labelled with its own id cannot occur with our link labels).
- run id: FlowBot's loader keys samples by run and asserts unique runs across caches (indexed_sample_io.py:181), so every
  part gets its own integer id.
"""
import json
import os
import resource
import sys
import time
import types

sys.path.insert(0, "/home/ubuntu/Research/Repos/multirelay/flowbot/src")
stub = types.ModuleType("models")
stub.Pipeline = type("Pipeline", (), {})
stub.MyTransformerEncoder = type("MyTransformerEncoder", (), {})
sys.modules["models"] = stub

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from siamese.preprocess import DataModifier, build_triplets  # noqa: E402

STATS = [("owd_std", "owd", "std"), ("rtt_std", "rtt", "std"), ("slr_avg", "slr", "mean"), ("slr_std", "slr", "std"),
         ("cwnd_avg", "cwnd", "mean"), ("cwnd_std", "cwnd", "std")]


def main(src, folder, tag, run_id, every, stats_out):
    np.random.seed(0)
    t = time.time()
    df = pd.read_csv(src)
    df["run"] = int(run_id)
    truth = df[["run", "flow", "time", "label"]].copy()
    tick = DataModifier.fetch_truth_for_segments(truth, interval=1.5)
    # stage-1 statistics, every segment
    seg = (df.time // 1.5) * 1.5
    g = df.assign(time=seg).groupby(["run", "flow", "time"])
    st = pd.concat([getattr(g[f], fn)().rename(name) for name, f, fn in STATS], axis=1).reset_index()
    st = st.merge(tick, on=["run", "flow", "time"])
    st["isbtnk"] = np.where(st.label.astype(str) == "-1", -1, 1)
    st.drop(columns=["label"]).to_csv(stats_out, index=False)
    # triplets on every k-th segment
    k = int(every)
    keep = ((df.time // 1.5).astype(int) % k) == 0
    xdf = df[keep].drop(columns=["label"]).reset_index(drop=True)
    tk = tick[((tick.time // 1.5).round().astype(int) % k) == 0].reset_index(drop=True)
    n_used = int(tk.time.nunique())            # build_triplets drops the rows of tk in place (preprocess.py:1010)
    os.makedirs(folder, exist_ok=True)
    build_triplets(xdf, tk, tag, 300, folder, fields=["owd", "rtt", "slr", "cwnd"])
    print(json.dumps({"tag": tag, "run_id": int(run_id), "segments_all": int(tick.time.nunique()),
                      "segments_used": n_used, "stats_rows": len(st),
                      "cache_mb": round(os.path.getsize(os.path.join(folder, f"indexed_samples_{tag}.pt")) / 1e6, 1),
                      "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
                      "wall_s": round(time.time() - t, 1)}))


if __name__ == "__main__":
    main(*sys.argv[1:7])

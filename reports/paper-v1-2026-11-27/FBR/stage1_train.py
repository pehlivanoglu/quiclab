"""FBR step 2 (the user starts it; FlowBot CPU venv, python -I): FlowBot's stage-1 classifier retrained with its own
DataBinClassifier.polish_stats_data (80 / 20 split) and fit_test('random_forest': RandomForestClassifier(n_estimators
100, max_depth 9), data_bin_classifier.py:221-222), on the statistics of the training runs (WORK/stats, validation runs
left out). Six features in the order the detection path computes them (siamese/pipeline.py:119-126); FlowBot's
trainer lists four (cwnd lines commented out, data_bin_classifier.py:57-64) while its released classifier and its
detection use six: we follow the detection path. np.random seeded (0).

    <cpu venv>/bin/python -I stage1_train.py   -> WORK/bin_cls/random_forest.pkl, WORK/bin_cls/fit_test_fbr.csv
"""
import glob
import json
import os
import sys
import types

sys.path.insert(0, "/home/ubuntu/Research/Repos/multirelay/flowbot/src")
stub = types.ModuleType("models")
stub.Pipeline = type("Pipeline", (), {})
stub.MyTransformerEncoder = type("MyTransformerEncoder", (), {})
sys.modules["models"] = stub

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from data_bin_classifier import DataBinClassifier  # noqa: E402

WORK = os.environ.get("FBR_WORK", "/home/ubuntu/Research/Repos/multirelay/fbr-work")
STATS = ["owd_std", "rtt_std", "slr_avg", "slr_std", "cwnd_avg", "cwnd_std"]


def main():
    np.random.seed(0)
    runs = json.load(open(os.path.join(WORK, "runs.json")))
    train = {r["run"] for r in runs if not r["val"]}
    files = [f for f in sorted(glob.glob(os.path.join(WORK, "stats", "*.csv.gz")))
             if os.path.basename(f).rsplit("-p", 1)[0] in train]
    df = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
    dbc = DataBinClassifier.__new__(DataBinClassifier)     # its __init__ reads the ns-3 layout; set the fields it uses
    dbc.stat_df = df[["run", "flow", "time"] + STATS + ["isbtnk"]].dropna().reset_index(drop=True)
    dbc.stats = STATS
    dbc.tag = "fbr"
    dbc.save_dir = os.path.join(WORK, "bin_cls")
    os.makedirs(dbc.save_dir, exist_ok=True)
    dbc.polish_stats_data(split=0.8)
    dbc.fit_test(algorithms=["random_forest"])
    print({"files": len(files), "segments": len(dbc.stat_df), "btnk share": float((dbc.stat_df.isbtnk == 1).mean())})


if __name__ == "__main__":
    main()

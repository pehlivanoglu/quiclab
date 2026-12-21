"""FlowBot detection on one exported table (runs under flowbot/.venv/bin/python -I; FlowBot's files unmodified).

    python -I fb_driver.py <out.json> <table.csv.gz> [<table.part001.csv.gz> ...] [--voters 9|1]

Several tables = time slices of one run (fb_export.py --slice): each is read with its own detector object and the
windows are concatenated (the 'ml' path has no state across windows). Python's and numpy's random generators are
seeded (0) once, so repeated runs give the same output (FlowBot's Chinese Whispers shuffles the node order with the
global random state; its code is not changed).

--voters 9 (default) = as released (predict_segment's n_voter = 9; with r_voter = 0.1 a flow gets
min(int(0.1 * n_bottlenecked), 9) voters, chinese_whispers.py:164, so fewer than 10 bottlenecked flows are never
grouped); --voters 1 = the nearest-neighbour path of the same code (Chinese Whispers, n_voter = 1; side row, user
2026-11-27), passed to predict_segment only.

Setting (user 2026-11-27): model src/models/final_model.pt (fields owd, rtt, slr, cwnd); the released code's
defaults otherwise: model_th 0.2 (final_clean_pipeline.py:833, detector.py:22), clustering = predict_segment's
9-voter voting (siamese/pipeline.py:156, 177), stage-1 classifier bin_cls/random_forest_93_92.pkl (detector.py:142),
interval 1.5 s = 300 samples of 5 ms (the model's seq_len), method 'ml' through CobottleneckDetector.classify.
The missing module `models` (imported by detector.py, unused on this path) is a stub injected at run time.
Output: per 1.5 s window [t_start, 1.5, [[flow, label], ...]] (B2's label form) and the stage-1 decision per window
[t_start, [[flow, bottlenecked 0 / 1], ...]] (FlowBot's own 'is this flow bottlenecked' classifier), CPU seconds.
"""
import json
import sys
import time
import types

FB = "/home/ubuntu/Research/Repos/multirelay/flowbot/src"
sys.path.insert(0, FB)
stub = types.ModuleType("models")
stub.Pipeline = type("Pipeline", (), {})
sys.modules["models"] = stub

import pandas as pd  # noqa: E402
import detector as D  # noqa: E402

MODEL = FB + "/models/final_model.pt"
MODEL_TH = 0.2
CLASSIFIER = FB + "/bin_cls/random_forest_93_92.pkl"
INTERVAL, T_UNIT = 1.5, 0.005
FIELDS = ["owd", "rtt", "slr", "cwnd"]


def main(dst, srcs, voters=9):
    import functools
    import random
    import numpy as np
    random.seed(0)
    np.random.seed(0)
    t0 = time.process_time()
    if voters != 9:
        D.predict_segment = functools.partial(D.predict_segment, n_voter=voters)
    W, S1 = [], []
    for src in srcs:
        w, s1 = one(src)
        W += w
        S1 += s1
    out = {"windows": W, "stage1": S1, "parts": len(srcs),
           "cpu_s": time.process_time() - t0, "setting": {"model": MODEL, "model_th": MODEL_TH, "classifier": CLASSIFIER,
                                                         "n_voter": voters, "interval": INTERVAL, "fields": FIELDS}}
    with open(dst, "w") as fh:
        json.dump(out, fh)


def one(src):
    df = pd.read_csv(src)
    stage1 = []
    orig = D.update_non_btnk_flows

    def wrapped(classifier, segment, flow_labels, skip=False):
        out = orig(classifier, segment, flow_labels, skip)
        stage1.append(sorted([int(f), int(out[f] == -1)] for f in out))
        return out
    D.update_non_btnk_flows = wrapped
    labels = df[["run", "flow", "label"]].drop_duplicates()        # per-flow placeholder labels (not read for detection)
    det = D.CobottleneckDetector(df.drop(columns=["label"]), FIELDS, INTERVAL, t_unit=T_UNIT, labels=labels,
                                 bin_classifier_path=CLASSIFIER, num_threads=1)
    det.set_model_th_field(MODEL, MODEL_TH, FIELDS)
    seq_len = int(round(INTERVAL / T_UNIT))
    t_max = df.time.max()
    selected = det._get_selected_dfs(0, t_max, seq_len)
    y = det.classify(0, t_max, selected, method="ml", seq_len=seq_len)
    wins = [(round(float(t), 3), sorted(int(f) for f in s.flow.unique())) for t, s in zip(det.ticks, selected)]
    assert len(wins) == len(y) == len(stage1), (len(wins), len(y), len(stage1))
    D.update_non_btnk_flows = orig
    return ([[t, INTERVAL, [[f, int(lab)] for f, lab in zip(fl, yy)]] for (t, fl), yy in zip(wins, y)],
            [[t, s] for (t, _), s in zip(wins, stage1)])


if __name__ == "__main__":
    a = sys.argv[1:]
    v = 9
    if "--voters" in a:
        i = a.index("--voters")
        v = int(a[i + 1])
        a = a[:i] + a[i + 2:]
    main(a[0], a[1:], v)

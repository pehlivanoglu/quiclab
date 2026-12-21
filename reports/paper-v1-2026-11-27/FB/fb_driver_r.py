"""FlowBot detection with a given clustering radius, storing the model output (note FB-2, 2026-11-28).
Runs under flowbot/.venv/bin/python -I. FlowBot's files unmodified; fb_driver.py unchanged and imported for its
setting (MODEL, CLASSIFIER, INTERVAL, T_UNIT, FIELDS, the `models` stub).

    python -I fb_driver_r.py <out.json> <out.npz> <th> <table.csv.gz> [<table.part001.csv.gz> ...]

Identical to fb_driver.py's 9-voter (released) path except: model_th = <th> (the clustering radius, passed to
predict_segment), and per 1.5 s window the model output is stored in <out.npz>:
  t (W,)              window start
  off (W + 1,)        row offsets into flow / z / fl
  flow (N,)           flow id per row (all flows of the window, sorted)
  z (N, 16) float32   the model's output vector per flow (latent, predict_segment)
  fl (N,)             stage-1 flow label before clustering (update_non_btnk_flows: -1 = bottlenecked, to be
                      clustered; other values = the label FlowBot gives a non-bottlenecked flow)
With these, recluster.py clusters any other radius without the model (same seed, same order of windows).
"""
import json
import sys
import time

sys.path.insert(0, "/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/FB")
import fb_driver as F  # noqa: E402  (inserts FlowBot's src and the models stub)
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

D = F.D


def one(src, th, rec):
    df = pd.read_csv(src)
    stage1, fls = [], []
    orig = D.update_non_btnk_flows

    def wrapped(classifier, segment, flow_labels, skip=False):
        out = orig(classifier, segment, flow_labels, skip)
        stage1.append(sorted([int(f), int(out[f] == -1)] for f in out))
        fls.append({int(f): int(v) for f, v in out.items()})
        return out
    D.update_non_btnk_flows = wrapped
    labels = df[["run", "flow", "label"]].drop_duplicates()
    det = D.CobottleneckDetector(df.drop(columns=["label"]), F.FIELDS, F.INTERVAL, t_unit=F.T_UNIT, labels=labels,
                                 bin_classifier_path=F.CLASSIFIER, num_threads=1)
    det.set_model_th_field(F.MODEL, th, F.FIELDS)
    seq_len = int(round(F.INTERVAL / F.T_UNIT))
    t_max = df.time.max()
    selected = det._get_selected_dfs(0, t_max, seq_len)
    y = det.classify(0, t_max, selected, method="ml", seq_len=seq_len)
    wins = [(round(float(t), 3), sorted(int(f) for f in s.flow.unique())) for t, s in zip(det.ticks, selected)]
    assert len(wins) == len(y) == len(stage1) == len(fls), (len(wins), len(y), len(stage1))
    D.update_non_btnk_flows = orig
    for (t, fl), fd in zip(wins, fls):
        z = np.asarray(det.latent_map[round(t, 3)], dtype=np.float32)
        assert z.shape == (len(fl), 16), (t, z.shape, len(fl))
        assert sorted(fd) == fl, (t, sorted(fd), fl)
        rec.append((t, fl, z, [fd[f] for f in fl]))
    return ([[t, F.INTERVAL, [[f, int(lab)] for f, lab in zip(fl, yy)]] for (t, fl), yy in zip(wins, y)],
            [[t, s] for (t, _), s in zip(wins, stage1)])


def main(dst, npz, th, srcs):
    import random
    random.seed(0)
    np.random.seed(0)
    t0 = time.process_time()
    W, S1, rec = [], [], []
    for src in srcs:
        w, s1 = one(src, th, rec)
        W += w
        S1 += s1
    out = {"windows": W, "stage1": S1, "parts": len(srcs), "cpu_s": time.process_time() - t0,
           "setting": {"model": F.MODEL, "model_th": th, "classifier": F.CLASSIFIER, "n_voter": 9,
                       "interval": F.INTERVAL, "fields": F.FIELDS}}
    with open(dst, "w") as fh:
        json.dump(out, fh)
    off = np.cumsum([0] + [len(r[1]) for r in rec])
    np.savez_compressed(npz, t=np.array([r[0] for r in rec]), off=off,
                        flow=np.concatenate([r[1] for r in rec]).astype(np.int32) if rec else np.zeros(0, np.int32),
                        z=np.concatenate([r[2] for r in rec]) if rec else np.zeros((0, 16), np.float32),
                        fl=np.concatenate([r[3] for r in rec]).astype(np.int64) if rec else np.zeros(0, np.int64))


if __name__ == "__main__":
    a = sys.argv[1:]
    main(a[0], a[1], float(a[2]), a[3:])

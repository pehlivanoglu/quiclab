"""S2-D Task 2: FlowBot cost per 1.5 s window on a given device (cpu or cuda), split into parts. Timing only; the stored
grouping results stay. FlowBot's files unchanged; fb_driver.py's setting (model, model_th 0.2, 9 voters, classifier,
fields, 1.5 s / 5 ms) imported unchanged.

    <venv python> -I fb_gpu.py <out.json> <device: cpu|cuda> <table.csv.gz> [<part> ...]

Per window (CobottleneckDetector.classify, method 'ml', as fb_driver.py), timed parts:
  prep      _get_array_from_segment (CPU, pandas -> numpy)
  stage1    update_non_btnk_flows (random forest, scikit-learn, CPU in both settings)
  h2d       torch.tensor(x).to(device) + synchronize (input transfer to the GPU; ~0 on cpu)
  model     model(x) + synchronize
  d2h       latent .cpu().numpy()
  cluster   FlowBot's cluster() as predict_segment calls it (CPU)
Warm-up: the first WARM = 10 windows of the run are timed but marked; the report leaves them out.
torch threads = 1 (as fb_driver / detector num_threads=1). Output also holds the labels and the latent vectors per window
(float32) for the equality check against the stored CPU output.
"""
import json
import sys
import time

sys.path.insert(0, "/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/FB")
import fb_driver as F  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import torch  # noqa: E402
from siamese.cluster import cluster  # noqa: E402

D = F.D
WARM = 10


def main(dst, device, srcs):
    import random
    random.seed(0)
    np.random.seed(0)
    torch.set_num_threads(1)
    dev = torch.device(device)
    T = []
    W = []
    Z = []

    def sync():
        if dev.type == "cuda":
            torch.cuda.synchronize()

    def predict_segment(model, x, max_iter=20, n_voter=9, th=0.4, flow_labels=None):
        t0 = time.perf_counter()
        xt = torch.tensor(x).to(dev)
        sync()
        t1 = time.perf_counter()
        lat = model(xt)
        sync()
        t2 = time.perf_counter()
        lat = lat.detach().cpu().numpy()
        t3 = time.perf_counter()
        y, fl, _ = cluster(lat, max_iter=max_iter, n_voter=n_voter, th=th, flow_labels=flow_labels)
        t4 = time.perf_counter()
        T[-1].update({"h2d": t1 - t0, "model": t2 - t1, "d2h": t3 - t2, "cluster": t4 - t3, "n_flow": int(x.shape[0])})
        Z.append(lat.astype(np.float32).tolist())
        return y, lat, fl
    D.predict_segment = predict_segment
    orig_s1 = D.update_non_btnk_flows

    def s1(classifier, segment, flow_labels, skip=False):
        T.append({})                      # a window starts with stage 1 (detector.py:352), then prep, then the model
        t = time.perf_counter()
        out = orig_s1(classifier, segment, flow_labels, skip)
        T[-1]["stage1"] = time.perf_counter() - t
        T[-1]["btnk"] = int(sum(1 for v in out.values() if v == -1))
        return out
    D.update_non_btnk_flows = s1
    for src in srcs:
        df = pd.read_csv(src)
        labels = df[["run", "flow", "label"]].drop_duplicates()
        det = D.CobottleneckDetector(df.drop(columns=["label"]), F.FIELDS, F.INTERVAL, t_unit=F.T_UNIT, labels=labels,
                                     bin_classifier_path=F.CLASSIFIER, num_threads=1)
        det.set_model_th_field(F.MODEL, F.MODEL_TH, F.FIELDS)
        det.model = det.model.to(dev)
        det.model.eval()
        orig_prep = det._get_array_from_segment

        def prep(segment, _o=orig_prep):
            t = time.perf_counter()
            x = _o(segment)
            T[-1]["prep"] = time.perf_counter() - t
            return x
        det._get_array_from_segment = prep
        seq_len = int(round(F.INTERVAL / F.T_UNIT))
        t_max = df.time.max()
        sel = det._get_selected_dfs(0, t_max, seq_len)
        with torch.no_grad():
            y = det.classify(0, t_max, sel, method="ml", seq_len=seq_len)
        W += [[round(float(t), 3), [int(f) for f in sorted(s.flow.unique())], [int(v) for v in yy]] for t, s, yy in zip(det.ticks, sel, y)]
    for i, t in enumerate(T):
        t["warm"] = i < WARM
    out = {"device": device, "gpu": torch.cuda.get_device_name(0) if dev.type == "cuda" else None, "torch": torch.__version__,
           "windows": len(T), "warm": WARM, "timing": T, "labels": W, "latent": Z}
    with open(dst, "w") as fh:
        json.dump(out, fh)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3:])

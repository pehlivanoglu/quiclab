"""Diagnosis only (no setting changed): pairwise distances of FlowBot's embeddings per 1.5 s window, against model_th.
    python -I fb_latent_check.py <table.csv.gz>   (flowbot venv)"""
import sys, types
sys.path[:0] = ["/home/ubuntu/Research/Repos/multirelay/flowbot/src", "/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/FB"]
m = types.ModuleType("models"); m.Pipeline = type("Pipeline", (), {}); sys.modules["models"] = m
import numpy as np, pandas as pd
import fb_driver as F
import detector as D
df = pd.read_csv(sys.argv[1])
labels = df[["run", "flow", "label"]].drop_duplicates()
det = D.CobottleneckDetector(df.drop(columns=["label"]), F.FIELDS, F.INTERVAL, t_unit=F.T_UNIT, labels=labels,
                             bin_classifier_path=F.CLASSIFIER, num_threads=1)
det.set_model_th_field(F.MODEL, F.MODEL_TH, F.FIELDS)
sel = det._get_selected_dfs(0, df.time.max(), 300)
det.classify(0, df.time.max(), sel, method="ml", seq_len=300)
d = []
for t, lat in det.latent_map.items():
    z = np.array(lat)
    for i in range(len(z)):
        for j in range(i + 1, len(z)):
            d.append(np.linalg.norm(z[i] - z[j]))
d = np.array(d)
print("pairs", len(d), "quantiles 1/10/50/90 %", np.round(np.percentile(d, [1, 10, 50, 90]), 3), "share < th", (d < F.MODEL_TH).mean())

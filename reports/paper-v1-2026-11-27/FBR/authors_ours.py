"""Task item 6, second part (ANSWER item 3b): our FlowBot driver, unchanged (FBR/fb_model_pass.py -> FB/fb_driver_r.py),
with the identified model on the authors' test inputs; F1 per scenario next to the authors' own stored F1.
Runs under flowbot/.venv/bin/python -I. Reading only on the authors' files.

    authors_ours.py table <xdf_pred_i-j.csv> <out.csv.gz>
        the authors' input rows in our export's column form (run, flow, time, owd, rtt, slr, cwnd, drop, label);
        values unchanged; label = 0 (placeholder, not read for detection, as in our exports).
    authors_ours.py score <stored detection dir> <our dir> <scenario>   -> JSON
        per window common to both (absolute window start): truth ys and flow order from the authors' predict_infos;
        our labels from <our dir>/<i-j>.json; FlowBot's compare_segment on both (ours, stored ml_v9_0.4).
        (The vectors were checked in authors_check.py with FlowBot's own entry.)
"""
import glob
import json
import os
import sys
import types

SRC = "/home/ubuntu/Research/Repos/multirelay/flowbot/src"
sys.path.insert(0, SRC)
stub = types.ModuleType("models")
stub.Pipeline = type("Pipeline", (), {})
stub.MyTransformerEncoder = type("MyTransformerEncoder", (), {})
sys.modules["models"] = stub

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

STORED_TAG = "ml_v9_0.4"


def table(src, dst):
    df = pd.read_csv(src, index_col=False)
    df["run"] = df["run"].astype("int64")
    df["flow"] = df["flow"].astype("int64")
    df["label"] = 0
    df[["run", "flow", "time", "owd", "rtt", "slr", "cwnd", "drop", "label"]].to_csv(dst, index=False)


def score(stored, ours, scen):
    import torch
    from siamese.pipeline import compare_segment
    rows = []
    for f in sorted(glob.glob(os.path.join(ours, "*.json"))):
        name = os.path.basename(f)[:-5]
        sp = os.path.join(stored, f"predict_infos_{name}.pt")
        if not os.path.exists(sp):
            continue
        d = torch.load(sp, map_location="cpu")
        (_, v), = d.items()
        (_, m), = v["infos"].items()
        th = m[STORED_TAG]
        W = {round(w[0], 3): dict(w[2]) for w in json.load(open(f))["windows"]}
        f_o, f_s, a_o, a_s, miss = [], [], [], [], 0
        for i, t in enumerate(sorted(th[2])):
            t = round(float(t), 3)
            fl = [int(x) for x in th[3][i]]
            if t not in W or any(x not in W[t] for x in fl):
                miss += 1
                continue
            y = list(th[0][i])
            mo, _ = compare_segment(y, [W[t][x] for x in fl])
            st, _ = compare_segment(y, list(th[1][i]))
            f_o.append(mo[2]); f_s.append(st[2]); a_o.append(mo[3]); a_s.append(st[3])
        rows.append({"scenario": scen, "run": name, "windows": len(f_o), "windows_missing": miss,
                     "f1_ours": float(np.mean(f_o)) if f_o else None, "f1_stored": float(np.mean(f_s)) if f_s else None,
                     "ari_ours": float(np.mean(a_o)) if a_o else None, "ari_stored": float(np.mean(a_s)) if a_s else None})
    print(json.dumps(rows))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "table":
        table(a[1], a[2])
    else:
        score(a[1], a[2], a[3])

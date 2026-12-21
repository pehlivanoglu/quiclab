"""Task item 6 (ANSWER item 3a): which two-input model of model.zip reproduces the authors' stored detections.
Runs under flowbot/.venv/bin/python -I. Reading only: the authors' test inputs (test_data/<scen>/prep_pred/xdf_pred_*,
truth_df_pred_*) and their stored detections (detection/<scen>_model_th_v9/predict_infos_*.pt, res_df_*.csv).

FlowBot's own detection entry is called unchanged: FinalCleanPipeline(300, owd/rtt/slr/cwnd).local_detect(run, model,
ts (default [0, 49.5]: the code default [0, 50] is refused by its own on-tick assert), methods=['ml'], model_th=0.4, max_flow=100000) = the defaults of final_clean_pipeline.py's detect mode
(the model file's own 'fields' are used by the detector; stage-1 classifier = the code default
bin_cls/random_forest_93_92.pkl; max_iter 10; n_voter 9 inside predict_segment). Output written to <out>/<tag>/.

    authors_check.py run <model.pt> <tag> <prep_pred dir> <out dir> <run> [<run> ...]
    authors_check.py compare <stored detection dir> <out dir> <tag> [<tag> ...]   -> JSON per tag

Compared per window (stored tag ml_v9_0.4 vs ours ml_0.4, same flows, same window times):
 - vectors: max |diff|, mean |diff|, and the correlation of the pairwise-distance matrices;
 - labels: ARI between our y_hat and the stored y_hat (Chinese Whispers is seeded, the authors' seed is unknown);
 - scores: F1 and ARI vs the truth per common window (FlowBot's compare_segment on the stored ys / y_hats), ours vs
   stored; windows only we produce (other ts) are counted, not scored.
"""
import glob
import json
import os
import random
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
import torch  # noqa: E402

STORED_TAG = "ml_v9_0.4"


def run(model, tag, prep, out, runs, ts=(0, 49.5)):
    os.chdir(SRC)  # the classifier default path is relative to src/
    import final_clean_pipeline as P
    od = os.path.join(out, tag)
    os.makedirs(od, exist_ok=True)
    for r in runs:
        random.seed(0)
        np.random.seed(0)
        p = P.FinalCleanPipeline(300, ["owd", "rtt", "slr", "cwnd"], None)
        p.local_detect(int(r), model, list(ts), prep, out_dir=od, max_flow=100000, methods=["ml"], model_th=0.4)


def _info(path):
    d = torch.load(path, map_location="cpu")
    (key, v), = d.items()
    (r, m), = v["infos"].items()
    return m


def _pd_corr(a, b):
    da = np.linalg.norm(a[:, None] - a[None], axis=2)
    db = np.linalg.norm(b[:, None] - b[None], axis=2)
    iu = np.triu_indices(len(a), 1)
    if len(iu[0]) < 2:
        return None
    return float(np.corrcoef(da[iu], db[iu])[0, 1])


def compare(stored, out, tags):
    from sklearn.metrics import adjusted_rand_score as ari
    from siamese.pipeline import compare_segment
    res = {}
    for tag in tags:
        acc = {"windows": 0, "windows_vec": 0, "max_abs": 0.0, "mean_abs": [], "pd_corr": [], "ari_labels": [],
               "f1_ours": [], "f1_stored": [], "ari_ours": [], "ari_stored": [], "runs": 0, "missing": []}
        for f in sorted(glob.glob(os.path.join(out, tag, "predict_infos_*.pt"))):
            name = os.path.basename(f)
            sp = os.path.join(stored, name)
            if not os.path.exists(sp):
                acc["missing"].append(name)
                continue
            mine = next(v for k, v in _info(f).items() if k.startswith("ml"))
            theirs = _info(sp)[STORED_TAG]
            acc["runs"] += 1
            tm, tt = sorted(mine[2]), sorted(theirs[2])
            for i, t in enumerate(tt):
                if t not in mine[2]:
                    continue
                j = tm.index(t)
                acc["windows"] += 1
                fl_m, fl_t = list(mine[3][j]), list(theirs[3][i])
                if fl_m == fl_t:
                    acc["ari_labels"].append(ari(theirs[1][i], mine[1][j]))
                mo, _ = compare_segment(list(mine[0][j]), list(mine[1][j]))
                st, _ = compare_segment(list(theirs[0][i]), list(theirs[1][i]))
                acc["f1_ours"].append(mo[2])
                acc["f1_stored"].append(st[2])
                acc["ari_ours"].append(mo[3])
                acc["ari_stored"].append(st[3])
                a, b = mine[2][t], theirs[2][t]
                if a is not None and b is not None and np.shape(a) == np.shape(b):
                    a, b = np.asarray(a, float), np.asarray(b, float)
                    acc["windows_vec"] += 1
                    acc["max_abs"] = max(acc["max_abs"], float(np.abs(a - b).max()))
                    acc["mean_abs"].append(float(np.abs(a - b).mean()))
                    c = _pd_corr(a, b)
                    if c is not None:
                        acc["pd_corr"].append(c)
            acc["extra_windows_ours"] = acc.get("extra_windows_ours", 0) + len(set(tm) - set(tt))
        for k in ["mean_abs", "pd_corr", "ari_labels", "f1_ours", "f1_stored", "ari_ours", "ari_stored"]:
            v = acc[k]
            acc[k] = {"mean": float(np.mean(v)) if v else None, "min": float(np.min(v)) if v else None, "n": len(v)}
        res[tag] = acc
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "run":
        ts = (0, 49.5)
        if "--ts" in a:
            i = a.index("--ts")
            ts = (float(a[i + 1]), float(a[i + 2]))
            del a[i:i + 3]
        run(a[1], a[2], a[3], a[4], a[5:], ts)
    else:
        compare(a[1], a[2], a[3:])

"""FBR detection pass, one model on one exported run (flowbot CPU venv, python -I). FlowBot's files unchanged;
FB/fb_driver_r.py (the released 9-voter path, model output stored) reused with the model, its input fields and the radius
given here; the stage-1 classifier is the one given (default: the released random_forest_93_92.pkl).

    fb_model_pass.py <model.pt> <fields: owd,slr | ...> <radius> <out.json> <out.npz> [--classifier PKL] <table parts...>
    fb_model_pass.py --stage1-only <out.json> [--classifier PKL] <table parts...>

The .npz keeps per window the 16 output values per flow and the stage-1 flow labels, so that both clustering paths can be
computed later without the model (FB/recluster.py): the detection path (stage-1 labels, max_iter 10) and the
cluster_update path (every flow as bottlenecked, max_iter 20).

--stage1-only (user note 2026-12-01, detector rows only): FlowBot's stage 1 alone, no model and no clustering. The same
windows as the detection path (det._get_selected_dfs(0, t_max, 300), the 1.5 s ticks) and the same call as
detector.py:350-352 (flow_labels all -1, then pipeline.update_non_btnk_flows with the given classifier). Output json:
"stage1" in the form of the full pass ([t, [[flow, bottlenecked 0 / 1], ...]] per window), "windows" empty.
"""
import json
import sys
import time

sys.path.insert(0, "/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/FB")
import fb_driver as F  # noqa: E402
import fb_driver_r as R  # noqa: E402


def stage1_only(dst, srcs):
    import random
    import numpy as np
    import pandas as pd
    random.seed(0)
    np.random.seed(0)
    D = F.D
    t0 = time.process_time()
    S1 = []
    for src in srcs:
        df = pd.read_csv(src)
        labels = df[["run", "flow", "label"]].drop_duplicates()
        det = D.CobottleneckDetector(df.drop(columns=["label"]), F.FIELDS, F.INTERVAL, t_unit=F.T_UNIT, labels=labels,
                                     bin_classifier_path=F.CLASSIFIER, num_threads=1)
        seq_len = int(round(F.INTERVAL / F.T_UNIT))
        selected = det._get_selected_dfs(0, df.time.max(), seq_len)
        for tick, seg in zip(det.ticks, selected):
            seg = seg.drop(columns=["label"]) if "label" in seg.columns else seg
            out = D.update_non_btnk_flows(det.classifier, seg, {f: -1 for f in seg.flow.unique()})
            S1.append([round(float(tick), 3), sorted([int(f), int(out[f] == -1)] for f in out)])
    with open(dst, "w") as fh:
        json.dump({"windows": [], "stage1": S1, "parts": len(srcs), "cpu_s": time.process_time() - t0,
                   "setting": {"stage1_only": True, "classifier": F.CLASSIFIER, "interval": F.INTERVAL}}, fh)


if __name__ == "__main__":
    a = sys.argv[1:]
    if "--classifier" in a:
        i = a.index("--classifier")
        F.CLASSIFIER = a[i + 1]
        a = a[:i] + a[i + 2:]
    if a[0] == "--stage1-only":
        stage1_only(a[1], a[2:])
        sys.exit()
    F.MODEL = a[0]
    F.FIELDS = a[1].split(",")
    R.main(a[3], a[4], float(a[2]), a[5:])

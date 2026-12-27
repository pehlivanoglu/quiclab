import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from evaluation.baselines.sbd.denoise import DeNoise  # noqa: E402
from evaluation.baselines.sbd.detector import CobottleneckDetector  # noqa: E402
from evaluation.baselines.sbd.sbd import SBDAlgorithm  # noqa: E402


def test_dcw_separates_two_correlated_groups() -> None:
    rng = np.random.default_rng(1)
    t = np.round(np.arange(0, 3.0, 0.01), 3)
    shared = [np.cumsum(rng.normal(0, 1e-3, len(t))) for _ in range(2)]
    rows = []
    for flow in range(6):
        owd = 0.02 + shared[flow // 3] + rng.normal(0, 1e-5, len(t))
        rows.append(pd.DataFrame({"run": "r", "flow": flow, "time": t, "owd": owd, "drop": 0, "label": 0}))
    df = pd.concat(rows, ignore_index=True)
    det = CobottleneckDetector(df, 1.5, t_unit=0.01, model_th=0.8)
    selected = det._get_selected_dfs(0, t.max(), 150)
    (labels, *_rest) = det.classify(0, t.max(), selected, method="dcw", seq_len=150)
    assert labels[0] == labels[1] == labels[2] and labels[3] == labels[4] == labels[5]
    assert labels[0] != labels[3]


def test_rmcat_non_bottlenecked_label_does_not_collide_with_a_group() -> None:
    # flows 0, 1 not bottlenecked (skew above c_s, no loss); flows 2, 3 bottlenecked, identical stats.
    # "run" (a string column, as in real SBD input) keeps iterrows rows as Python ints for its df.query
    df = pd.DataFrame({"run": "r", "time": 0.35, "flow": [0, 1, 2, 3], "skew_est": [0.5, 0.5, -0.5, -0.5],
                       "var_est": 0.01, "freq_est": 0.0, "pkt_loss": 0.0})
    labels = SBDAlgorithm().rmcat_clustering(df).set_index("flow").group
    assert labels[2] == labels[3]
    assert len({labels[0], labels[1], labels[2]}) == 3


def original(self, segment):
    """_dcw_classify_segment of FlowBot, verbatim"""
    # TODO(Bowen): use pairwise flow owd correlations
    # TODO(Bowen): when using all flat signals, out is nan

    level = 6
    n_flow = segment.flow.nunique()
    th = self.model_th or 0.5

    d1 = DeNoise(segment)
    d2 = DeNoise(segment)
    flow_list = [-1 for i in range(n_flow)]
    group_number = 0
    flow_list[0] = 0

    for flow1 in range(n_flow): # how many flow we need to deal with?
        # flow 1/2 is the index, while flow 1/2_seg is the real flow number
        flow1_seg = segment.flow.unique()[flow1]
        d1.load_flow(flow1_seg)
        if d1.flow.nunique() == 1:
            # print(f' Warning: flow {flow1} has only one value, set group to NaN!')
            flow_list[flow1] = -1
            continue
        coe1 = d1.dwt(level)
        d1.threshold(coe1)
        coe1 = d1.soft_threshold(coe1)
        out1 = d1.idwt(coe1)
        for flow2 in range(flow1 + 1, n_flow):
            flow2_seg = segment.flow.unique()[flow2]
            d2.load_flow(flow2_seg)

            if d2.flow.nunique() == 1:
                # print(f' Warning: flow {flow2} has only one value, set group to NaN!')
                flow_list[flow2] = -1
                continue
            coe2 = d2.dwt(level)
            d2.threshold(coe2)
            coe2 = d2.soft_threshold(coe2)
            out2 = d2.idwt(coe2)
            std1 = np.std(out1) if np.std(out1) else 1
            std2 = np.std(out2) if np.std(out2) else 1
            # assert np.std(out1) != 0 and np.std(out2) != 0, \
            #     f'flow {flow1} and {flow2} has std 0 in out!'
            assert not (np.isnan(std1) or np.isnan(std2)), \
                f'flow {flow1} and {flow2} has NaN in out!'
            out1 = (out1 - np.mean(out1)) / (std1 * len(out1))
            out2 = (out2 - np.mean(out2)) / (std2)
            result = np.correlate(out1, out2)
            if result[0] > th:
                if flow_list[flow2] == -1:
                    flow_list[flow2] = flow_list[flow1]
                else:
                    flow_list[flow1] = min(flow_list[flow1], flow_list[flow2])
                    flow_list[flow2] = min(flow_list[flow1], flow_list[flow2])
            elif flow_list[flow2] == -1:
                group_number = group_number + 1
                flow_list[flow2] = group_number
    for flow1 in range(n_flow):
        if flow_list[flow1] == -1:
            group_number += 1
            flow_list[flow1] = group_number

    return flow_list


def test_the_faster_dcw_gives_the_same_groups() -> None:
    """Also with flat delays (first, middle, last), with a flow whose noise filter leaves nothing, and near the threshold"""
    rng = np.random.default_rng(2)
    n = 300
    seen = set()
    for case in range(25):
        flows = int(rng.integers(1, 14))
        shared = np.cumsum(rng.normal(0, 1e-3, (3, n)), axis=1)
        owd = [0.02 + shared[i % 3] + np.cumsum(rng.normal(0, 1e-3 * rng.uniform(0, 1), n)) for i in range(flows)]
        for i in rng.choice(flows, rng.integers(0, 3)) if case % 2 else [0]:
            owd[i] = np.full(n, 0.03)
        if case % 3 == 0:
            owd[-1] = np.full(n, 0.03)
            owd[-1][5] += 1e-9
        segment = pd.concat([pd.DataFrame({"flow": 3 * i, "time": np.arange(n) * 0.005, "owd": x}) for i, x in enumerate(owd)]).sort_values(["time", "flow"])
        det = CobottleneckDetector(pd.concat([segment.assign(run="r", drop=0, label=0)]), 1.5, model_th=(None, 0.8, 0.95)[case % 3])
        assert det._dcw_classify_segment(segment) == original(det, segment)
        seen.add(len(set(original(det, segment))))
    assert len(seen) > 4

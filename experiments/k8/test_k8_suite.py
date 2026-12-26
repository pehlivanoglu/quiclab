"""K8 planner (k8_suite.py): the planned YAML matches experiment-matrix-runs.csv."""
from __future__ import annotations

import collections
import csv
import json
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k8_suite as k8  # noqa: E402

ROWS = k8.load_rows()
BY = {r.id: r for r in ROWS}
CSV = {r["id"]: r for r in csv.DictReader(k8.MATRIX_CSV.open())}


def _plan(row, tmp_path):
    p = k8.plan_run(row, tmp_path, "test")
    k8.P.validate(p)
    scen = yaml.safe_load(p.scenario.read_text())
    topo = yaml.safe_load(p.topology.read_text())
    meta = json.loads((tmp_path / f"{p.name}-plan.json").read_text())
    wins = json.loads((tmp_path / f"{p.name}-windows.json").read_text())
    return p, scen, topo, meta, wins


def test_csv_has_the_designed_blocks():
    assert collections.Counter(r.block for r in ROWS) == {"main": 100, "fq_codel": 10, "loss": 10, "join": 5, "abr": 12}
    assert all(r.abr == "off" for r in ROWS if r.block != "abr") and all(r.abr == "on" for r in ROWS if r.block == "abr")
    assert BY["J05"].clients == 20 and BY["J05"].leaves == [10, 6, 4]


@pytest.mark.parametrize("rid", ["M001", "M017", "M050", "M099", "F03", "L07", "A05", "J01", "J02", "J03", "J04", "J05"])
def test_plan_matches_design(rid, tmp_path):
    row = BY[rid]
    p, scen, topo, meta, wins = _plan(row, tmp_path)
    assert not p.violations
    shaped = [e for e in meta["egress"].values() if e["shaped"]]
    # capacities equal the design CSV (same sizing rule, same floor)
    assert round(max(e["C_e_mbps"] for e in shaped)) == int(CSV[rid]["max_link_mbps"])
    assert abs(sum(e["C_e_mbps"] for e in shaped) - float(CSV[rid]["sum_link_cap_mbps"])) <= 1.0
    # per-flow share rule everywhere; lifted egresses carry their actual calm load
    lim = 0.25 if row.s >= 0.5 else 0.15
    for e in shaped:
        for c in e["clients"]:
            assert meta["client_rates_kbps"][c] / 1000 * k8.P.WIRE / e["C_e_mbps"] <= lim + 1e-9
        u_actual = (e["D_e_mbps"] + e["BG_e_mbps"]) / e["C_e_mbps"]
        assert abs(u_actual - e["U"]) < 2e-3
        assert e["lifted"] == (e["U"] != row.U)
    pub = topo["publishers"]["pub"]
    assert pub["send_buffer_ms"] == 500 and pub["cc_algo"] == k8.CC[row.cc]
    subs = {k: v for k, v in topo["subscribers"].items() if k != "sub-ctrl"}
    assert len(subs) == row.clients
    assert all(v["rate_kbps"] in pub["ladder_kbps"] for v in topo["subscribers"].values())
    assert sorted(v["rate_kbps"] for v in subs.values()) == sorted(k8.client_kbps(row.rates_mbps))
    assert scen["duration_s"] == 600.0
    # path profile (IETF levels): one-way delay per client, truncated-normal jitter, loss on every access link
    (kind, *arg), jit = k8.PATHS[row.path]
    allowed = arg[0] if kind == "set" else None
    one_way = []
    for cond in scen["links"]:
        if cond["to"] in subs:
            ow = k8.P.FEED_MS + cond["forward"]["delay_ms"]
            one_way.append(ow)
            if kind == "fixed":
                assert ow == arg[0]
            elif kind == "spread":
                assert arg[0] - 1e-6 <= ow <= arg[1] + 1e-6
            else:
                assert ow in allowed
            assert cond["forward"].get("jitter_ms", 0) == jit
            if jit:
                assert cond["forward"]["jitter_distribution"] == "truncnormal" and cond["forward"]["jitter_keep_order"]
            # declared lossless (netem present); the loss starts at T0 by link events
            assert cond["forward"].get("loss_pct", 0) == 0 and cond.get("reverse", {}).get("loss_pct", 0) == 0
            if row.loss_pct:
                on = {(e["direction"], e["loss_pct"]) for e in scen["events"] if e["type"] == "link"
                      and e["from"] == cond["from"] and e["to"] == cond["to"] and e["at_s"] == 0}
                assert on == {("forward", row.loss_pct), ("reverse", row.loss_pct)}
    assert sorted(one_way) == pytest.approx(sorted(k8.one_way_delays(row.path, row.clients, row.seed)), abs=1e-3)
    assert wins, "no stimulus windows"
    assert all(w["end"] <= 600.0 for w in wins)


def test_mix_aqm_map(tmp_path):
    assert k8.mix_map("LEAF") == {"root": "pie"}
    assert k8.mix_map("U4") == {"root": "pie", "L1": "pfifo", "X": "codel", "L2": "pfifo", "Y": "codel",
                                "L3": "pfifo", "L4": "codel"}
    assert k8.mix_map("PAR3") == {"A": "pfifo", "B": "codel", "C": "pie"}
    row = next(r for r in ROWS if r.aqm == "mix" and r.topology == "U3")
    _, scen, _, meta, _ = _plan(row, tmp_path)
    by_hop = {e["hop"]: n for n, e in meta["egress"].items() if e["shaped"]}
    for r, cfg in scen["routers"].items():
        for b, q in cfg["egress"].items():
            name = by_hop.get(f"{r}->{b}")
            if name:
                assert q["aqm"] == k8.mix_map("U3")[name]


def test_every_pfifo_queue_is_150_ms(tmp_path):
    seen = 0
    for row in (r for r in ROWS if r.aqm in ("pfifo", "mix") and r.block == "main"):
        _, scen, _, meta, _ = _plan(row, tmp_path)
        assert meta["pfifo_limit_ms"] == 150
        for e in (e for e in meta["egress"].values() if e["shaped"]):
            r, b = e["hop"].split("->")
            q = scen["routers"][r]["egress"][b]
            if q["aqm"] == "pfifo":
                seen += 1
                assert 150 <= q["queue_limit_packets"] * 12 / e["C_e_mbps"] < 151
    assert seen > 20


def test_background_paths_have_a_base_rtt_of_20_to_50_ms(tmp_path):
    rtts = set()
    for rid in ("M001", "M017", "M050", "J05"):
        _, scen, topo, meta, _ = _plan(BY[rid], tmp_path)
        delay = {(c["from"], c["to"], way): c.get(way, {}).get("delay_ms", 0) for c in scen["links"] for way in ("forward", "reverse")}
        for route in topo["traffic"]["routes"].values():
            tx, a, b, rx = route["path"]
            assert delay[(a, b, "forward")] == delay[(a, b, "reverse")] == 0, "no netem on the traced egress"
            assert delay[(tx, a, "reverse")] == delay[(b, rx, "forward")] == 0, "the delay sits on the hosts"
            rtts.add(delay[(tx, a, "forward")] + delay[(b, rx, "reverse")])
    assert len(rtts) > 5 and all(20 <= x <= 50.01 for x in rtts)


@pytest.mark.parametrize("aqm", ["pie", "codel", "mix"])
def test_pie_and_codel_limit_grows_with_the_link(aqm, tmp_path):
    seen = set()
    for row in (r for r in ROWS if r.aqm == aqm and r.block == "main"):
        _, scen, _, meta, _ = _plan(row, tmp_path)
        for e in (e for e in meta["egress"].values() if e["shaped"]):
            r, b = e["hop"].split("->")
            q = scen["routers"][r]["egress"][b]
            if q["aqm"] == "pfifo":
                continue
            ms = q["queue_limit_packets"] * 12 / e["C_e_mbps"]
            assert q["queue_limit_packets"] >= 1000 and ms >= 150
            assert q["queue_limit_packets"] == 1000 or ms < 151
            seen.add(q["queue_limit_packets"] > 1000)
    assert True in seen


@pytest.mark.parametrize("family", ["surge", "ramp", "tcp", "web", "persist"])
def test_events_rotate_evenly_over_depths(family, tmp_path):
    row = next(r for r in ROWS if r.topology == "U4" and r.event == family and r.block == "main")
    _, _, _, meta, wins = _plan(row, tmp_path)
    depth = {n: e["depth"] for n, e in meta["egress"].items() if e["shaped"]}
    per = collections.Counter(depth[w["target"]] for w in wins)
    assert set(per) == {1, 2, 3, 4}
    assert max(per.values()) - min(per.values()) <= 1


def test_churn_roles_per_leaf(tmp_path):
    row = BY["J05"]
    _, scen, topo, _, wins = _plan(row, tmp_path)
    ev = [e for e in scen["events"] if e["type"] in ("join", "leave")]
    for leaf in "abc":
        assert {"type": "join", "subscriber": f"{leaf}2", "at_s": 80.0} in [
            {k: e[k] for k in ("type", "subscriber", "at_s")} for e in ev]
        assert any(e["type"] == "leave" and e["subscriber"] == f"{leaf}3" and e["at_s"] == 300.0 for e in ev)
        assert any(e["type"] == "join" and e["subscriber"] == f"{leaf}5" and e["at_s"] == 400.0 for e in ev) == (f"{leaf}5" in topo["subscribers"])
    assert len({e["subscriber"] for e in ev if e["type"] == "join"} & {e["subscriber"] for e in ev if e["type"] == "leave"}) == 0
    for w in wins:   # a churned client is expected only while it is present
        if 300.0 < w["start"]:
            assert not any(c.endswith("3") and len(c) == 2 for c in w["expected"])


def test_flow_count_within_schema(tmp_path):
    big = max(ROWS, key=lambda r: float(CSV[r.id]["sum_link_cap_mbps"]))
    _, scen, _, _, _ = _plan(big, tmp_path)
    assert all(len(e.get("flow_weights", [])) <= 256 for e in scen["events"])
    assert k8.P.surge_weights(100.0) == [2.5] * 40          # 2.5 Mb/s flows below 500 Mb/s
    assert len(k8.P.surge_weights(706.0)) <= k8.P.MAX_FLOWS + 1


@pytest.mark.parametrize("which", ["rate", "cc", "topo", "events"])
def test_smoke_sets_plan(which, tmp_path):
    rows = k8.smoke_rows(which, ROWS)
    assert rows
    for r in rows:
        p = k8.plan_run(r, tmp_path, "t")
        k8.P.validate(p)
        assert not p.violations


def test_path_profiles_are_the_ietf_levels():
    assert k8.one_way_delays("D2-default", 4, 1) == [50.0] * 4
    assert sorted(k8.one_way_delays("D1-short", 4, 1)) == [10.0, 15.0, 20.0, 25.0]
    assert sorted(k8.one_way_delays("D3-mixed", 5, 1)) == [10.0, 25.0, 50.0, 100.0, 150.0]
    assert sorted(k8.one_way_delays("D5-long-jitter", 3, 1)) == [100.0, 125.0, 150.0]
    assert {p: j for p, (_, j) in k8.PATHS.items()} == {"D1-short": 0.0, "D2-default": 0.0, "D3-mixed": 0.0,
                                                         "D4-default-jitter": 5.0, "D5-long-jitter": 10.0}
    assert collections.Counter(r.path for r in ROWS if r.block == "main") == {p: 20 for p in k8.PATHS}


def test_two_seeds_repetition_major_and_twins_matched():
    sel, _ = k8.select(ROWS, ["main", "fq_codel", "loss", "join", "abr"], "off")
    reps = k8.repeated(sel, 2)
    assert len(reps) == 2 * len(sel) == 274
    assert [r.rep for r in reps] == [1] * len(sel) + [2] * len(sel)
    by = {(r.id, r.rep): r for r in reps}
    for r in reps:
        assert r.seed == r.design_seed + k8.REP_SEED_STEP * (r.rep - 1)
        assert r.name.endswith(f"-r{r.rep}")
        if r.twin_of:   # a twin runs with its main run's seed in every repetition
            assert r.seed == by[(r.twin_of, r.rep)].seed
    assert len({r.name for r in reps}) == len(reps)
    assert by[("M001", 1)].rates_mbps == by[("M001", 2)].rates_mbps   # the design does not change

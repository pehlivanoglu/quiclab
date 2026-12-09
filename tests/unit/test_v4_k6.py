"""Campaign K6 planner pieces (2026-11-26/27): GOP length, T-CHAIN3, seeds and block order."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import v3_gate  # noqa: E402
import v3_suite as v3  # noqa: E402
import v4_suite as v4  # noqa: E402


def test_gop_only_written_when_set():
    t = v4.build4("base", "", 0.30, 0.50, 1, {})
    assert "gop_ms" not in t.topo["publishers"]["pub"]
    t = v4.build4("base", "", 0.30, 0.50, 1, {"gop_ms": 500})
    assert t.topo["publishers"]["pub"]["gop_ms"] == 500
    t = v4.build4("split4l", "", 0.30, 0.50, 1, {"gop_ms": 2000})
    assert t.topo["publishers"]["pub"]["gop_ms"] == 2000


def test_chain3_one_bottleneck_per_position():
    base = v4.build4("base", "", 0.30, 0.50, 1, {})
    for pos, i in v4.CHAIN_POS.items():
        t = v4.build4("chain3", "", 0.30, 0.50, 1, {"cong": pos})
        hops = {e.hop: e for e in t.egress.values()}
        assert set(hops) == set(v4.CHAIN_HOPS)
        main = t.egress["main"]
        assert main.hop == v4.CHAIN_HOPS[i]
        assert main.cap == base.egress["main"].cap and main.bg == base.egress["main"].bg   # sized as T-BASE
        for e in t.egress.values():
            if e.name != "main":
                assert not e.shaped and e.bg == 0   # unshaped, no background (user 2026-11-27)
        assert set(t.rates) == set(v3.CLIENTS_STD)


def test_chain3_plan_targets_only_main(tmp_path):
    c = v4.Cell("E4", "sburst", "chain-mid", "chain3", ("pfifo",), seeds=(1,), opts={"cong": "mid"})
    p = v4.plan_run(c, "pfifo", 1, tmp_path, "K6", seed_base=v4.K6_SEED_BASE)
    import json
    plan = json.loads((tmp_path / f"{p.name}-plan.json").read_text())
    assert plan["seed"] == v4.K6_SEED_BASE + 1 and plan["rep"] == 1
    assert {n: e["shaped"] for n, e in plan["egress"].items()} == {"h1": False, "main": True, "h3": False}
    assert v3_gate.target_hops(plan, []) == {"r2->r3"}   # v4 rule (shaped egresses), no special marking


def test_k6_cells_and_order():
    cells = v4.k6()
    assert {c.block for c in cells} == {"E1", "E2", "E3", "E4"}
    n = {b: sum(len(c.aqms) * len(c.seeds) for c in cells if c.block == b) for b in ("E1", "E2", "E3", "E4")}
    assert n == {"E1": 24, "E2": 12, "E3": 12, "E4": 18}
    assert all(max(c.seeds) <= 3 for c in cells)
    assert v4.K6_SEED_BASE + 1 > 105   # above every existing seed (1-10) and the held-out seeds (101-105)

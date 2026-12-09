#!/usr/bin/env python3
"""QUIC B2 comparison (acceptance Q5; user 2026-11-20: matched ACK mode only): the spec section-5 measures of
simulation/simlab/stageb_compare.py (imported read-only, measure() unchanged) on the QUIC B2 set, next to the testbed
and the TCP stand-in (stageB2-streams, ack matched), with the same limits and verdict rule.

    nice -n 19 .venv/bin/python3 simulation/quic/qcompare.py rows      # measure the 22 QUIC runs (resumable)
    nice -n 19 .venv/bin/python3 simulation/quic/qcompare.py tables    # -> reports/sim-quic/b2/tables-matched.md

Sources:
  QUIC     simulation/quic/runs/quic-b2-matched (rows written here: reports/sim-quic/b2/rows-matched.jsonl)
  testbed  reports/sim-stageB2-streams/rows-matched.jsonl "testbed" (K1 counterparts)
  TCP      reports/sim-stageB2-streams/rows-matched.jsonl "sim"
Grouping alignment: min RTT "running" (causal, scripts/grouping_adapter.py default since 2026-11-20) on every column:
the QUIC rows are measured with it; the testbed / TCP SETS values are replaced by the running-alignment values of the
min-RTT gate (reports/sim-minrtt-fix/gate-new.jsonl, the same stageb_compare.sets_scores call). Every other testbed /
TCP measure does not depend on the alignment. FLAG: picoquic's BBR is not mvfst's BBR; ACK policy = recorded patch
matched to the testbed.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
QUICLAB = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "simlab"))
OUT = QUICLAB / "reports" / "sim-quic" / "b2"
import paths  # noqa: E402  (quiclab first, else the external disk; user 2026-11-21)
QRUNS = paths.resolve(HERE / "runs" / "quic-b2-matched")
TAG = "matched"   # rows-<TAG>.jsonl; a BBR variant folder (user 2026-11-21) gives its own: python3 qcompare.py rows quic-b2-matched-bbr1
TCP_ROWS = QUICLAB / "reports" / "sim-stageB2-streams" / "rows-matched.jsonl"
GATE = QUICLAB / "reports" / "sim-minrtt-fix" / "gate-new.jsonl"


def rows() -> None:
    import stageb_compare as c
    OUT.mkdir(parents=True, exist_ok=True)
    dest = OUT / f"rows-{TAG}.jsonl"
    done = {json.loads(x)["name"] for x in dest.read_text().splitlines()} if dest.exists() else set()
    with dest.open("a") as fh:
        for rd in sorted(QRUNS.iterdir()):
            if rd.name in done or not (rd / "sim" / "scored.json").exists():
                continue
            tb = Path(json.loads((rd / "sim" / "meta.json").read_text())["testbed_run"])
            try:
                row = {"name": rd.name, "sim": c.measure(rd, "sim", tb)}
            except Exception as e:  # noqa: BLE001
                row = {"name": rd.name, "error": repr(e)}
            fh.write(json.dumps(row, default=float) + "\n")
            fh.flush()
            print(rd.name, "error" if "error" in row else "done", flush=True)


def fmt(x, n=3):
    return "-" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.{n}f}"


def sets_row(s: dict, k: str):
    v = (s or {}).get(f"V {k}") or {}
    lf = (v.get("levels") or {}).get("leaf")
    p = v.get("pairs") or [0] * 5
    return (lf[2] if lf else None, p[0] / (p[0] + p[1]) if p[0] + p[1] else None,
            p[0] / (p[0] + p[2]) if p[0] + p[2] else None)


def med(xs):
    xs = sorted(x for x in xs if x is not None and not (isinstance(x, float) and math.isnan(x)))
    return None if not xs else (xs[len(xs) // 2] if len(xs) % 2 else (xs[len(xs) // 2 - 1] + xs[len(xs) // 2]) / 2)


def tables() -> None:
    import stageb_compare as c
    tcp = {r["name"]: r for r in map(json.loads, TCP_ROWS.read_text().splitlines())}
    q = {r["name"]: r for r in map(json.loads, (OUT / f"rows-{TAG}.jsonl").read_text().splitlines())}
    gate = {r["name"]: r for r in map(json.loads, GATE.read_text().splitlines())} if GATE.exists() else {}
    for n, r in tcp.items():   # running-alignment SETS (min-RTT gate) for the testbed and TCP columns
        tbn = Path(r["testbed"]["run"]).name
        if f"testbed/{tbn}" in gate:
            r["testbed"]["sets"] = gate[f"testbed/{tbn}"]["sets"]
        if f"sim/matched/{n}" in gate:
            r["sim"]["sets"] = gate[f"sim/matched/{n}"]["sets"]
    names = [n for n in tcp if n in q and "error" not in q[n]]
    L = [f"# QUIC B2 comparison (QUIC set: {TAG}), testbed vs TCP stand-in vs QUIC", "",
         "FLAG: picoquic's BBR is not mvfst's BBR. ACK policy: recorded patch matched to the testbed (mvfst). Grouping "
         "alignment: running min RTT (causal) on every column. Limits and verdict rule: stageb_compare.LIMITS "
         "(spec section 5; spread / delay: 30 % or one 33 ms tick).", "",
         f"Pairs: {len(names)} of 22" + (f"; QUIC errors: {[n for n in q if 'error' in q[n]]}" if any('error' in v for v in q.values()) else ""), "",
         "## Summary: pairs within the limit (rows with a defined value on both sides)", "",
         "| measure | limit | TCP ok | QUIC ok | pairs | testbed median | TCP median | QUIC median |", "|---|---|---|---|---|---|---|---|"]
    detail = []
    for key, (kind, lim) in c.LIMITS.items():
        okt = okq = npair = 0
        rows_ = []
        for n in names:
            tb, sm, qq = tcp[n]["testbed"].get(key, math.nan), tcp[n]["sim"].get(key, math.nan), q[n]["sim"].get(key, math.nan)
            vt, vq = c.agree(key, tb, sm), c.agree(key, tb, qq)
            if vt != "n/a" and vq != "n/a":
                npair += 1
                okt += vt == "ok"
                okq += vq == "ok"
            rows_.append(f"| {n} | {fmt(tb)} | {fmt(sm)} | {vt} | {fmt(qq)} | {vq} |")
        L.append(f"| {key} | {kind} {lim} | {okt} | {okq} | {npair} | {fmt(med(tcp[n]['testbed'].get(key) for n in names))} | "
                 f"{fmt(med(tcp[n]['sim'].get(key) for n in names))} | {fmt(med(q[n]['sim'].get(key) for n in names))} |")
        detail += [f"\n### {key} (limit {kind} {lim})\n", "| run | testbed | TCP | TCP verdict | QUIC | QUIC verdict |",
                   "|---|---|---|---|---|---|", *rows_]
    extra = ("gt3B_p", "gt3B_r", "spread_p99_ms", "spread_n", "stim_member_hit", "v2_delay_p90_ms", "v2_fa_min", "d1bw_p",
             "d1bw_r", "gop_drops_per_client_min", "rate_in_stimulus")
    L += ["", "## No limit (medians over the pairs)", "", "| measure | testbed | TCP | QUIC |", "|---|---|---|---|"]
    for key in extra:
        L.append(f"| {key} | {fmt(med(tcp[n]['testbed'].get(key) for n in names))} | "
                 f"{fmt(med(tcp[n]['sim'].get(key) for n in names))} | {fmt(med(q[n]['sim'].get(key) for n in names))} |")
    stim = [n for n in names if "calm" not in n]
    L += ["", f"## SETS (frozen, k = 2 / 3), {len(stim)} stimulus pairs: median (min-max)", "",
          "| value | testbed | TCP | QUIC |", "|---|---|---|---|"]
    for k in ("k2", "k3"):
        for i, lab in enumerate(("leaf F1", "pair precision", "pair recall")):
            cols = []
            for side in ("testbed", "tcp", "quic"):
                xs = [sets_row((tcp[n]["testbed"] if side == "testbed" else tcp[n]["sim"] if side == "tcp" else q[n]["sim"]).get("sets"), k)[i]
                      for n in stim]
                v = [x for x in xs if x is not None]
                cols.append(f"{fmt(med(v), 2)} ({fmt(min(v), 2)}-{fmt(max(v), 2)})" if v else "-")
            L.append(f"| {lab}, {k} | " + " | ".join(cols) + " |")
    L += ["", "### SETS per pair (k = 2: leaf F1 / pair P / pair R)", "", "| run | testbed | TCP | QUIC |", "|---|---|---|---|"]
    for n in stim:
        cell = lambda s: " / ".join(fmt(x, 2) for x in sets_row(s, "k2"))  # noqa: E731
        L.append(f"| {n} | {cell(tcp[n]['testbed'].get('sets'))} | {cell(tcp[n]['sim'].get('sets'))} | {cell(q[n]['sim'].get('sets'))} |")
    (OUT / f"tables-{TAG}.md").write_text("\n".join(L + ["", "## Per pair"] + detail) + "\n")
    print(f"{len(names)} pairs -> {OUT / f'tables-{TAG}.md'}")


if __name__ == "__main__":
    if len(sys.argv) > 2:   # a variant folder under simulation/quic/runs: rows-<tag>.jsonl / tables-<tag>.md
        QRUNS = paths.resolve(HERE / "runs" / sys.argv[2])
        TAG = sys.argv[2].removeprefix("quic-b2-")
    {"rows": rows, "tables": tables}[sys.argv[1]]()

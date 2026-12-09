#!/usr/bin/env python3
"""Share of BBR phases, emulation (mvfst) vs TCP stand-in vs picoquic, on the B2 comparison pairs (user 2026-11-20,
Q6 addition: numbers only, no condition). Light, read-only:

    nice -n 19 .venv/bin/python3 simulation/quic/phase_share.py

Per run and client, from <pub>/<sub>-acks.csv (phase column): the share of ACK rows and the share of time (each row's
phase held until the next row) in each phase, in calm time (stageb_compare.calm_mask: after warm-up, before
shut-down, outside every stimulus window -1 s / +3 s) and in stimulus windows ([start, end] of grouping/windows.json).
Sources:
  emulation    the K1 testbed counterparts of the B2 pairs (mvfst, the testbed's own acks.csv)
  tcp          simulation/runs/stageB2-streams/streams-matched (the B2 reference, ack-matched)
  quic-*       simulation/quic/runs/quic-b2-<mode> when present (picoquic; mapped phase names, video_quic.h bbrPhase)
Split (user check 2026-11-20: pooled shares hide per-client differences): client role "control" (sub-ctrl, the
unshared control client) vs "shared" (every other client); and the startup block at connection start
("startup_initial": the rows from the first row while the phase stays startup) vs later startup episodes ("startup").
Phase source on every side: the controller's own state logged with each ACK row (testbed qvideo/src/Server.cpp
bbrPhase, mvfst bbrStats.state; stand-in flow.h TcpBbrObs::phase, ns-3 TcpBbr state; QUIC video_quic.h bbrPhase).
Writes reports/sim-quic/phase-share.md and phase-share.json. FLAG: picoquic's BBR is not mvfst's BBR.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

HERE = Path(__file__).resolve().parent
QL = HERE.parents[1]
sys.path.insert(0, str(QL / "simulation" / "simlab"))
import stageb  # noqa: E402
import paths  # noqa: E402  (quiclab first, else the external disk; user 2026-11-21)
import stageb_compare as sc  # noqa: E402  (sys.path for det_eval)
import det_eval as d  # noqa: E402

OUT = QL / "reports" / "sim-quic"
PHASES = ["startup_initial", "startup", "drain", "probe_bw", "probe_rtt"]
ROLES = ("shared", "control")
CONTROL = "sub-ctrl"


def epoch_mono_ns(rd: Path) -> int:
    ev = pd.read_csv(rd / "events.csv", nrows=1)
    assert ev["event"][0] == "epoch"
    return int(ev["applied_mono_ns"][0]) - round(float(ev["applied_s"][0]) * 1e9)


def run_shares(rd: Path) -> dict | None:
    pubs = rd / "publishers"
    if not pubs.exists():
        return None
    pub = next(pubs.iterdir())
    duration = float(yaml.safe_load((rd / "scenario.yaml").read_text())["duration_s"])
    wins = sc.windows(rd)
    e0 = epoch_mono_ns(rd)
    acc = {(r, m): {"acks": defaultdict(float), "time": defaultdict(float)} for r in ROLES for m in ("calm", "stimulus")}
    for f in sorted(pub.glob("*-acks.csv")):
        role = "control" if f.name == f"{CONTROL}-acks.csv" else "shared"
        a = pd.read_csv(f, usecols=["mono_us", "phase"])
        if len(a) < 2:
            continue
        t = (a["mono_us"].to_numpy() * 1000 - e0) / 1e9
        dt = np.diff(t, append=t[-1])
        ph = a["phase"].astype(str).to_numpy().astype(object)
        k0 = int(np.argmax(ph != "startup")) if (ph != "startup").any() else len(ph)
        ph[:k0] = "startup_initial"
        calm = sc.calm_mask(t, wins, duration)
        stim = np.zeros(len(t), bool)
        for w in wins:
            stim |= (t >= w["start"]) & (t <= w["end"])
        for name, m in (("calm", calm), ("stimulus", stim)):
            for p in set(ph[m]):
                k = m & (ph == p)
                acc[(role, name)]["acks"][p] += float(k.sum())
                acc[(role, name)]["time"][p] += float(dt[k].sum())
    out = {}
    for (role, name), v in acc.items():
        o = out.setdefault(role, {}).setdefault(name, {})
        for kind in ("acks", "time"):
            tot = sum(v[kind].values())
            o[kind] = {p: round(x / tot, 4) for p, x in sorted(v[kind].items())} if tot else {}
        o["seconds"] = {p: round(x, 2) for p, x in sorted(v["time"].items())}
    return out


def main() -> None:
    sources = {"emulation": lambda name, tb: tb,
               "tcp": lambda name, tb: paths.resolve(QL / "simulation" / "runs" / "stageB2-streams" / "streams-matched") / name}
    for mode in ("picoquic", "matched", "fixed"):
        base = HERE / "runs" / f"quic-b2-{mode}"
        if base.exists():
            sources[f"quic-{mode}"] = (lambda b: (lambda name, tb: b / name))(base)
    rows = []
    for name, tb, _sim, seed in stageb.runs("matched", "streams"):
        for src, where in sources.items():
            rd = where(name, tb)
            if not rd.exists():
                continue
            s = run_shares(rd)
            if s:
                rows.append({"pair": name, "source": src, **s})
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "phase-share.json").write_text(json.dumps(rows, indent=1) + "\n")
    srcs = [s for s in sources if any(r["source"] == s for r in rows)]
    lines = ["# BBR phase share: emulation (mvfst) vs TCP stand-in vs picoquic (numbers only, no condition)", "",
             "FLAG: picoquic's BBR is not mvfst's BBR; picoquic states are mapped to mvfst's four names "
             "(simulation/quic/quicsimq/video_quic.h bbrPhase). TCP stand-in: ns-3 TcpBbr.", "",
             f"Pairs: the B2 comparison runs (stageb.py CELLS x seeds 1-2). Sources present: {', '.join(srcs)}.",
             "Calm: after warm-up, before shut-down, outside every stimulus window -1 s / +3 s. Stimulus: [start, end].",
             "Median over pairs (min-max in brackets); per pair in phase-share.json.", ""]
    for role in ROLES:
      for window in ("calm", "stimulus"):
        for kind in ("acks", "time"):
            lines += [f"## {role} clients, {window}, share of {'ACK rows' if kind == 'acks' else 'time'}", "",
                      "| source | pairs | " + " | ".join(PHASES) + " | other |", "|---|---|" + "---|" * (len(PHASES) + 1)]
            for src in srcs:
                vals = [r[role][window][kind] for r in rows if r["source"] == src and r.get(role, {}).get(window, {}).get(kind)]
                if not vals:
                    lines.append(f"| {src} | 0 | " + " | ".join("-" for _ in PHASES) + " | - |")
                    continue
                cells = []
                for p in PHASES:
                    x = [v.get(p, 0.0) for v in vals]
                    cells.append(f"{np.median(x):.3f} [{min(x):.3f}-{max(x):.3f}]")
                other = [sum(val for k, val in v.items() if k not in PHASES) for v in vals]
                lines.append(f"| {src} | {len(vals)} | " + " | ".join(cells) + f" | {np.median(other):.3f} |")
            lines.append("")
    (OUT / "phase-share.md").write_text("\n".join(lines) + "\n")
    print(f"written {OUT / 'phase-share.md'}: {len(rows)} run rows, sources {srcs}")


if __name__ == "__main__":
    main()

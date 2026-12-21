# papersim: QUIC simulation for the paper baselines

Shared by `baselines/hayes-2020` and `baselines/flowbot-2023`. It runs paper scenarios in the project's QUIC simulation (picoquic over ns-3) with three additions the simulator does not have: several video servers, forced per-flow paths, and TCP PPBP background bursts. Nothing under `simulation/` is written; the simulator's code is used as it is now.

## How it stays consistent with the simulator

- **C++:** `build.py` generates `build/papersim.cc` from `simulation/quic/quicsimq/quicsimq.cc` on every build and adds `papersim_ext.h` through 10 small source edits. Each edit must match exactly once, so a simulator change at one of those places stops the build with a message. Video sender, QUIC, queues, monitors and UDP background are compiled from the simulator's own headers. The program links against the simulator's ns-3 / picoquic libraries with the compiler flags of the simulator's own `quicsimq` target (read from its `build.ninja`).
- **Rebuild on change:** `build/stamp.json` holds a hash of every input (simulator sources, these files, libraries, build flags). `simrun.py` rebuilds before a run when any of them changed.
- **Python:** `simrun.py` imports the simulator's `plan.py`, `run.py` and `qrun.py` unchanged. Only `plan.build` is recompiled in memory from its current source with three edits (several publishers, path records, one `videoparams` per publisher); same exactly-once rule.
- **Equivalence:** without the additions papersim must reproduce the simulator exactly. Checked 2026-12-17: the edited `plan.build` gives identical plans for all 23 stage B2 testbed runs. Byte-for-byte output check: `check_equivalence.sh` (user runs it, ~10 s).
- **Provenance:** every run's `sim/meta.json` gets `build.papersim` = {stamp, plan_edits}, next to the simulator's own build ids.

## Use

From `quiclab/`:

```bash
.venv/bin/python baselines/papersim/build.py            # build if stale (also done by simrun.py)
.venv/bin/python baselines/papersim/build.py --check
bash baselines/papersim/check_equivalence.sh            # byte-for-byte vs a stage B2 run
.venv/bin/python3 baselines/papersim/simrun.py <plan folder> <out>/quic-<set>/<run> --seed N --cc newreno|bbr1|cubic [qrun.py options]
```

Batches (user starts them): pipe the `commands` output of a baseline into `batch.sh JOBS LOG`; it skips finished runs, restarts interrupted ones and checks the disk before each run:

```bash
.venv/bin/python baselines/flowbot-2023/sim.py commands --seed 1 | bash baselines/papersim/batch.sh 4 baselines/flowbot-2023/runs/quic-sim/batch-s1.log
```

`<plan folder>`: `topology.yaml` + `scenario.yaml` (QuicLab format). Optional `papersim.yaml`:

```yaml
tcp_bg:                       # PPBP events sent as one TCP connection per burst, application-paced at the burst rate
  <ppbp event id>: {cc: TcpNewReno, mss: 1448}
```

Forced paths: a subscriber's `path` in `topology.yaml` (forward and reverse routes). Several publishers: as in `topology.yaml` for Mininet; each publisher runs its own QUIC server with its own `publishers/<id>/` records.

TCP bursts write `traffic/<id>-bursts.csv` and `traffic/<id>-tcp.csv` (bytes received); they have no per-packet records.

## SBD on the baselines (`pooled.py`)

As in both papers (FlowBot's evaluation code runs every detector, its own and Hayes', on all flows of a run; Hayes groups at the sink, which sees all flows), SBD groups all flows of a run together, while each flow's detector input stays its own server's (sender-side) measurement. Decided by the user 2026-12-17 (only this mode).

The analysis tools open a run through `scripts/det_eval.Run`, which assumes one publisher. `pooled.py` patches `det_eval` at import time (no file changed, no data copied):
- `Run.sender_file` and `path_hops` use each flow's own server;
- the shadow detector replay runs once per server on that server's flows and the events are merged: one replay process shares state across its flows (checked: pooling all flows in one replay changed a server's events, 2113 vs 2408), so this keeps each server's detector exactly as if alone (test);
- `Run.aqm` also for the per-egress router format of the baseline scenarios.

Single-server runs are unchanged: same `Run` attributes, byte-identical `grouping_adapter.py` output on two stage B2 runs (one with 95 grouping events, 285k onset rows).

```bash
.venv/bin/python baselines/papersim/pooled.py servers RUN
.venv/bin/python baselines/papersim/pooled.py run -- scripts/grouping_adapter.py RUN --onsets shadow --out grouping-pooled
```

Scoring needs each baseline's own queue-based ground truth (not built yet); the adapter's printed P/R use the project's topology truth and are not the paper metric.

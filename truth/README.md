# Paper ground truths: gt-flowbot, gt-hayes

Two ground truths taken from the papers used as baselines, computed for any run (testbed, simulation, paper baseline) from the router queue samples. User decision 2026-12-17: kept for every run from now on, written into the run folder (`<run>/gt-flowbot/`, `<run>/gt-hayes/`); existing runs are not processed.

```bash
.venv/bin/python truth/gt_flowbot.py RUN [RUN ...] [--out DIR]
.venv/bin/python truth/gt_hayes.py RUN [RUN ...] [--out DIR]
.venv/bin/python -m pytest -q truth
```

| | gt-flowbot | gt-hayes |
|---|---|---|
| Source | Song et al. 2023 §IV-F and the authors' code (`flowbot/src/siamese/preprocess.py`) | Hayes et al. 2020 §VI-B.2 |
| Queue signal | mean queue over the last 50 ms (10 samples at 5 ms) | "queue does not empty" over T = 350 ms |
| Flow label | the flow's path queue with the largest mean if >= 50 packets, else -1 | the stable bottleneck on its path (>= 50 % of the last 15 intervals, delay adjusted), else -1; `multi` if several with different flow sets (ignored in the paper) |
| Time base | 5 ms, plus 1.5 s detection intervals (most frequent label) | 350 ms intervals |
| Files | `labels.csv` (run-length), `intervals.csv`, `meta.json` | `links.csv`, `labels.csv`, `meta.json` |

Candidates are every router egress on a flow's forward path with queue samples (FlowBot had two per flow). Queue samples: the 5 ms queue CSV where the run has it, else the coarser one (`meta.json` records which; gt-hayes flags spacing above T/4, where short empties can be missed). Paper-silent choices are listed in each script's docstring. The flows' own publishers and forced paths are honoured (several servers). Testbed runs only: on an egress with a netem delay, the queue also counts the packets that just wait out the delay (netem is a queue in Linux); about departure rate x delay packets are removed (`delay_line_packets` in `meta.json`). Without this, gt-hayes marked delay-only access links as bottlenecks (TEACUP smoke run); excluding such egresses instead would drop real bottlenecks (K1-K3, v3 have shaped access links with delay). Simulation runs apply delay in the channel and need no correction.

Generated automatically at the end of every run (user decision 2026-12-17, option a):
- testbed: `quiclab/orchestrator/mininet_backend.py` `_paper_truths`, after the GT-Q health check, before the run folder is handed back (checked in the Docker image on a copy of a K1 run);
- simulation: `simulation/simlab/run.py` `paper_truths`, after `sim/meta.json` (also every papersim run, which goes through it);
- TEACUP: `baselines/hayes-2020/scenarios.py run`.
A failure is logged and never fails the run.

`scripts/gt_flowbot.py` is an older, different port (any queue above the threshold marks the flow congested, no bottleneck choice); it is unchanged.

# Repository cleanup plan (2026-12-21)

Goal: drop every old run, scenario and report; keep only what the new K8 campaign and its analysis need; give the repository a clear layout.

Status: **plan only.** Nothing has been deleted or moved. Every deletion is done by the user, or by Claude only after an explicit "go" for that list.

## 1. Facts this plan rests on

| Item | Size | Files | In git |
|---|---|---|---|
| `.runs/` (old campaigns K6, K7, rerun, smokes) | 77 GB | 63 084 | no |
| `reports/` | 50 GB | 18 696 (517 .py, 679 .md) | 547 files |
| `simulation/runs/` | 100 GB | — | no |
| `simulation/quic/` (picoquic build + ns-3 work dirs) | 15 GB | — | partly |
| `qvideo/build` + `qvideo/build-k5` | 3.5 GB | — | no |
| `baselines/` (Hayes 425 MB, FlowBot 141 MB) | 566 MB | 3 365 | 12 files |
| `scripts/` | 3.5 MB | 71 .py, 20 .sh | 89 |
| `/home/ubuntu/analysis-cache` (outside the repo) | 18 GB | — | no |
| External disk `/mnt/sbddisk/quiclab` (reports + simulation backups) | 152 GB | — | no |

**The analysis code is not only in `scripts/`.** The frozen pipeline the paper uses lives partly inside report folders:

| Piece | Where it is now | Imports from |
|---|---|---|
| Detector v3, n = 6 | `scripts/shadow_v3_n6.py`, `scripts/shadow_v3.py` | `shadow_v2_step1` and others in `scripts/` |
| Paper detection scoring | `reports/paper-v1-2026-11-27/F6/paper_score.py` | `D4/d4score.py`, `D4/d4score3.py`, `B/b3.py`, `B/breport.py` |
| Rescoring | `reports/paper-v1-2026-11-27/R/rescore.py` | `R/cfgscore.py`, `f6pass`, `k5_contrib` (reports/k5-contrib-2026-11-19), `r2` (reports/detector-r2-2026-11-16), `det_eval` |
| GT-L chain fix | `reports/paper-v1-2026-11-27/D4/gtl_fix.py` | — |
| Grouping v2 (frozen) | `reports/paper-v1-2026-11-27/grouping_v2.py` | `C7/c7.py`, `readers.py`, `cbuild.py` |
| Step-B scoring helpers | `reports/scoring-audit-2026-11-19/stepb_report.py` | — |
| Paper baselines | `baselines/papersim/pooled.py` | `scripts/det_eval.py` and the baseline folders |

Deleting `reports/` before these are moved would leave the K8 runs with no detector scoring and no grouping v2.

The K8 runner (`scripts/k8_suite.py`) and its per-run hooks reach 34 modules of `scripts/` (static import closure), many of them old (det_matrix, grouping_campaign, shadow_v2_*) pulled in by `det_eval.py`.

## 2. Target layout

```
quiclab/
  quiclab/            testbed core (config, orchestrator, router_trace, runtime)      - unchanged
  qvideo/             video server / client (C++); build/ stays, build-k5/ goes
  campaign/           K8 runner: k8_suite + the parts of v3_suite / v4_suite it uses, run hooks, checks
  truth/              GT-L (gt3 + gtl_fix), GT-Q / GT-H (gtq), gt_flowbot, gt_hayes, gt1 / gt2 if still used
  detector/           shadow_v3 + the frozen n = 6 settings
  grouping/           the grouping engine (already here) + grouping v2 (from reports/)
  scoring/            paper scoring and rescoring, one entry point
  baselines/          paper baselines (Hayes 2020, FlowBot 2023, papersim, sbd) - data trimmed
  simulation/         simlab + ns-3 / picoquic patches (code only; runs go)
  docs/               specs that still apply, the K8 design, references, this plan
  tests/              unit tests + golden tests (section 4, phase 2)
  configs/            only what tests and K8 use
```

## 3. What goes, what stays

| Path | Action | Size freed | Condition |
|---|---|---|---|
| `.runs/2026-11-19_2030_v4-rerun`, K6 smoke folders, `pinfix-scenarios`, loose `.runs/*.md/.csv` | delete | ~6 GB | none |
| `.runs/2026-11-27_0036_v4-K6`, `.runs/2026-12-01_0527_v4-K7` | delete | ~72 GB | **after** the golden reference (phase 2) |
| `reports/` (everything) | delete | 50 GB | after phase 3 moved the code and the K8 docs out; git history keeps every tracked file |
| `simulation/runs/` | delete | 100 GB | ask the simulation session first (its rule: only it edits simulation/) |
| `simulation/quic/` work dirs | check | up to 15 GB | the picoquic / ns-3 build needed by the planned simulation stays |
| `qvideo/build-k5` | delete | 0.2 GB | `qvideo/build` holds the current mvfst build |
| `scripts/` | most go | — | keep only what phase 3 moves; the rest is in git history |
| `shadow/` (old detector work) | delete | 1.5 MB | after the detector move confirms nothing imports it |
| `intuition/`, `intuition-graphs/`, `matched/`, `visualizer/`, `replay-studies-spec.md`, root `TODO.md` | delete or archive | 6 MB | user decides per item |
| `configs/scenarios`, `configs/topologies` | trim | — | keep files the tests load |
| `baselines/hayes-2020`, `baselines/flowbot-2023` data | trim | up to ~0.5 GB | keep code, models and what pooled.py needs |
| `/home/ubuntu/analysis-cache/*` | delete | 18 GB | after phase 2 (it holds the only derived rows of the deleted v3 / K1–K5 runs) |
| External disk `quiclab/reports`, `quiclab/simulation` | delete | 152 GB (external) | user decides |
| `research_notes/` | move to `docs/research/` | — | — |

## 4. Phases

**Phase 0. Decisions (user).**
1. Confirm section 3, item by item.
2. Git: allow one commit of the current tree and a tag `pre-cleanup-2026-12` before anything is removed. Code and report text then stay recoverable at no disk cost; run data is not in git and goes for good.
3. Timing: the K8 campaign reads `scripts/` while it runs. Do the restructuring (phase 3) on a separate git branch / worktree, and merge it between seed 1 and seed 2, or after the campaign. Never move code under a running campaign.

**Phase 1. Safety tag.** Commit + tag (only with the user's OK; no Claude attribution, as the user's rule says).

**Phase 2. Golden reference (before any code moves).** On a few K7 runs (still on disk), run the current pipeline end to end: per-run hooks, GT-L + gtl_fix, GT-Q / GT-H, gt_flowbot / gt_hayes, detector n = 6, paper scoring, grouping v2, papersim baselines. Store the small outputs under `tests/golden/`. Every later step must reproduce them byte for byte.

**Phase 3. Restructure (branch).** Move the pieces of section 1 into the target layout, one area at a time (truth → detector → scoring → grouping → campaign), replacing the `sys.path` hops between report folders with package imports. Drop dead code paths. After each area: unit tests + golden tests + `k8_suite --plan-only` for all 274 runs.

**Phase 4. Docs.** Move the K8 design (`Video SBD matrix v3.md`, its references and runs CSV) and the ground-truth spec v1.2 to `docs/`. Rewrite the README: what the testbed is, how to run K8 (smoke, seed 1, seed 2), how to analyse a run.

**Phase 5. Delete (user, or Claude after "go").** In the order of section 3; `df` before and after each step.

**Phase 6. Verify.** Full unit suite, golden tests, `k8_suite --plan-only`, one K8 smoke run on the cleaned tree.

## 5. Out of scope unless the user adds them

The sibling projects next to `quiclab/` in `/home/ubuntu/Research/Repos/multirelay/` (flowbot, flowbot-data, fbr-work, grouping-ml, moq-testbed, moqlivemock-svc, warp-player-svc, webrtc).

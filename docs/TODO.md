# TODO

The only to-do list. Delete an item when it is done; git keeps it. Decisions and facts are in [NOTES.md](NOTES.md). "User" means the user starts it or decides it.

## 1. Testbed fixes, before anything is recorded

These exist on branch `grouping-v2` but not here:

- [ ] `a65c648`: lower the RED burst where the kernel refuses it
- [ ] `8868b8b`: keep run files in memory during a run (slow disk writes paused the sender and lost trace events)
- [ ] `9618fea`: match packets hop by hop
- [ ] `1a1cbea`: do not fail a run for known harmless deviations
- [ ] `15b6b37`: 1 % loss only, and recording faulty runs again. Then update the loss table in the [matrix](design/experiment-matrix.md).

New:

- [ ] PIE and CoDel queue limit: 150 ms of the link's rate, at least 1000 packets. A patch exists for `grouping-v2` and does not apply here.

## 2. Record the campaign

- [ ] User: smoke runs, then all 250 runs from scratch (about 73 h). Commands are in the [README](README.md#k8-campaign).
- [ ] After the first PIE and CoDel runs: check that the new queue limit is in place.

## 3. Check the pipeline step by step

- [ ] 1. Design: check the remaining source values against the papers and RFCs; list confounded factors
- [ ] 2. Scenario preparation: check the load of tcp and web events
- [ ] 3. Run
- [ ] 4. Recording
- [ ] 5. Health check
- [ ] 6. Ground truth
- [ ] 7. Detector
- [ ] 8. Detector scoring
- [ ] 9. Grouping
- [ ] 10. Grouping scoring
- [ ] 11. Report

## 4. Truth and scoring

- [ ] User decides the open questions in [ground-truth.md](design/ground-truth.md):
  - GT-L without GT1 and GT2: which queue counts as "on the path"?
  - Episodes whose delay is only in the sender's queue: show separately (suggested) or leave out?
  - How early may an alarm start: 0.5 s or 1 s?
  - When is a link congested, and which clients are affected? How is a partly affected leaf scored?
- [ ] Write the one scorer with tests: `python -m scoring <run or campaign>`
- [ ] Remove GT1 and GT2 from the code and from the step after each run

## 5. Detector and grouping

- [ ] GCC-based detector: `detector/gcc.py` is only the algorithm. Add the reader for a run, with alarms timed at the ACK's arrival at the sender, and tests. The hold rules are on `grouping-v2` (`analysis/scripts/persistence`).
- [ ] Make `baselines/flowmate/flowmate.py` and `baselines/sbd/sbdfix.py` run on their own: they were saved from `reports/` and still import code from there
- [ ] Controlled pairs, same path: Copa with and without jitter; synchronised and shifted keyframes
- [ ] User decides: Copa limits itself on jitter paths. Keep mvfst's default or try `copaUseRttStanding`?
- [ ] Run the baselines on the new recordings

## 6. Code clean-up

- [ ] Remove our own detectors and grouping: `shadow/`, `grouping/`, `scripts/shadow_*`, `scripts/sets_*`, `scripts/grouping_*`. First detach `scripts/det_eval.py` and the step after each run, which still import parts of them.
- [ ] Remove the scripts of old campaigns. `k8_suite.py` builds on `v3_suite.py` and `v4_suite.py`, so those parts must move first.
- [ ] Correct code comments that name moved or removed pages (`shaping.py`, `router_metrics.py`, `run_k8.sh`, `sbd_baselines.py`, `requirements.txt`, `batch_guard.py`)

## 7. Later

- [ ] ABR in sender and client, then the 12 ABR runs
- [ ] Simulation block of the matrix (18 scenarios × 2 seeds); 10,000 clients last
- [ ] Next rebuild of the QUIC simulation: correct the comment in `video_quic.h` about the 10th timeout
- [ ] ECN and L4S
- [ ] Fixed client player for QoE
- [ ] Live detector on the server (today everything is replayed offline)
- [ ] Scenario designer in the browser

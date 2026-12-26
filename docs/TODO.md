# TODO

The only to-do list. Delete an item when it is done; git keeps it. Decisions and facts are in [NOTES.md](NOTES.md). "User" means the user starts it or decides it.

The old campaigns before K8, our own detectors and grouping, and the GT1 / GT2 / GT3 (GT-L) / GT-Q code were removed on 2026-12-25. They are in git at `985546a`.

## 1. Rewrite (user writes these from scratch)

- [ ] Congestion ground truth ([spec](design/ground-truth.md), `truth/congestion.py`): fix the proposed values after the pilot runs, without looking at GT-Q
- [ ] GT-Q validation table (section 6 of the spec), only after the labels are frozen
- [ ] New scenarios: longest one-way path delay is 100 ms (user, 2026-12-25). 50 of the 137 K8 runs go up to 150 ms (D3, D5): shorten them
- [ ] New scenarios: review the mild ones and reduce them. Small queues (pfifo50, CoDel, PIE) cannot add 100 ms on their own, so these runs may have no episode
- [ ] New scenarios: no CUBIC with random loss, no Copa with jitter in the main campaign (user, 2026-12-25, after the pilot; both are congested all the time). K8 rows to change: CUBIC with loss L06 L07; Copa with jitter M008 M012 M026 M038 M040 M043 M053 M056 M062 M073 F08 F10 J03 L01 (A10 A12: ABR, not run)
- [ ] New scenarios: leave every client enough calm time (more than 10 % of the run), otherwise its normal latency is measured too high and episodes are missed. Check `ambiguous_s` and `clear_s` in `truth/congestion-clients.csv` of the pilot runs. Too little: lower the loss or the bitrate
- [ ] Hayes scenarios (`baselines/hayes-2020/scenarios.py`): change them a little so that they have enough calm time too. In an old smoke run the clients were congested 86-93 % of the time. List every difference from the paper in [baselines](design/baselines.md)
- [ ] Scenarios and the campaign runner, starting from K8 (`scripts/k8_suite.py` with `v3_suite.py` and `v4_suite.py`). K8 can still make its plans (`--plan-only`), but not run: its checks after each run used the removed truths. Remove it when the new campaign works. Worth taking over: a bad recording (`quiclab/recording.py`) is moved out and recorded once more, and three bad ones in a row stop the campaign.
- [ ] One scorer for all experiments: `python -m scoring <run or campaign>`

## 2. Before the first campaign

- [ ] Read them: health checks, no sending pauses, no lost trace events, new queue limit in place
- [ ] Check the load of tcp and web events

## 3. Detector and baselines

- [ ] GCC-based detector: `detector/gcc.py` is only the algorithm. Add the reader for a run, with alarms timed at the ACK's arrival at the sender, and tests. The hold rules are on `grouping-v2` (`analysis/scripts/persistence`).
- [ ] User decides: unit of the variability and the distance limit in Hayes's clustering. The paper gives neither ([baselines](design/baselines.md)).
- [ ] Controlled pairs, same path: Copa with and without jitter; synchronised and shifted keyframes
- [ ] User decides: Copa limits itself on jitter paths. Keep mvfst's default or try `copaUseRttStanding`?
- [ ] Run the baselines on the new recordings

## 4. Code

- [ ] `baselines/papersim/test_papersim.py::test_plan_unchanged_for_simulator_plans` fails: it needs a deleted run
- [ ] Correct code comments that name moved or removed pages (`shaping.py`, `router_metrics.py`, `sbd_baselines.py`, `requirements.txt`, `batch_guard.py`)

## 5. Later

- [ ] ABR in sender and client
- [ ] Simulation: one QUIC stream per frame, like the testbed since 2026-12-25 (the simulator still sends one per GOP)
- [ ] Simulation: the simulator stays, its old batch planners and scoring were removed. It needs new plans from the new scenarios; 10,000 clients last
- [ ] Next rebuild of the QUIC simulation: correct the comment in `video_quic.h` about the 10th timeout
- [ ] ECN and L4S
- [ ] Fixed client player for QoE
- [ ] Live detector on the server (today everything is replayed offline)
- [ ] Scenario designer in the browser

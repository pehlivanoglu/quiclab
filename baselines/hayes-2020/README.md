# Hayes-2020 scenarios

This QuicLab baseline adapts the TEACUP experiment in Section VI-A of [Hayes et al. (2020)](../../papers/Online_Identification_of_Groups_of_Flows_Sharing_a_Network_Bottleneck.pdf). Each subscriber represents a measured flow from the paper. Explicit publisher-to-subscriber paths reproduce the order in which a flow encounters shared links. The experiments use the installed QuicLab runner, video application, topology builder and traffic generator. All baseline-specific inputs and outputs live here.

From the quiclab directory, use:

```bash
.venv/bin/python baselines/hayes-2020/scenarios.py list
.venv/bin/python baselines/hayes-2020/scenarios.py validate
.venv/bin/python baselines/hayes-2020/scenarios.py smoke Hayes-2020-TEACUP-1bdp-reverse
.venv/bin/python baselines/hayes-2020/scenarios.py run Hayes-2020-TEACUP-0.5bdp --seed 2
```

Validation generates topology.yaml, scenario.yaml and membership.yaml under configs/<case>/<seed> and checks the two runner inputs together. The membership file lists potential shared links with their directed edges and subscriber IDs. Measured queue histories in runs/<run-id>/router-metrics show when queues actually formed. Runs receive unique IDs and include snapshots of both runner inputs. The smoke command compresses event times and durations tenfold into 18 seconds for a wiring check. Normal runs last 180 seconds. The normal QuicLab Docker image and privileged Mininet execution are required for runs. See [verification](reports/verification.md).

## TEACUP (Figures 1–2)

Two pairs of QUIC NewReno video subscribers traverse separate 10 Mbps access links, then the same 25 Mbps forward link. Each path has 50 ms of propagation per direction. Each access link carries four Poisson UDP streams and a seeded heavy-tailed ON/exponential OFF source that continues across the common link. Buffer limits scale with 0.5, 1 or 2 bandwidth-delay products, using the paper's 100 ms base RTT and 1000-byte packet convention. Each depth has an optional common reverse bottleneck with 90% offered background load. QuicLab uses rate-targeted video in place of greedy TCP iperf sources. Application traffic and finite sampled bursts affect realized utilization.

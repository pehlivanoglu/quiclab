"""Recordings unlike the training: does a detector trained on experiments/training.py still work? (docs/design/training.md). The user starts them.

    .venv/bin/python experiments/run.py plan robustness                                             # 39 runs of 5 minutes
    .venv/bin/python experiments/run.py start robustness --only E1-slow-overflow-fps60,E1-slow-overflow-upload --campaign .runs/<folder> --truth-only
    .venv/bin/python experiments/run.py start robustness --campaign .runs/<folder> --truth-only --background     # goes on after that trial of two

Five kinds of the training, each in eight versions: a reference, the same once more, and six in which ONE thing differs. Everything else, also every
random number, is the same within a kind. Two recordings of one plan still differ: the two references show by how much. The draws are new.
Test only: never for training or settings.
"""
from __future__ import annotations

import copy
import random
from dataclasses import replace

from experiments import training as T
from experiments.parts import queue
from quiclab.campaign import Plan
from quiclab.config.schema import AbrConfig, PublisherConfig

FIRST_DRAW = 101                                         # the training counts its draws from 1, so the two never meet
KINDS = ("E1", "E4", "E7", "E9", "E11")
FPS, GOP_MS = 60, 2000
TICKS = FPS // PublisherConfig().fps                     # the bitrate adaptation counts frames: so many times more for the same time
FAST_ABR = {"mode": "full", "hold_ticks": TICKS * AbrConfig().hold_ticks, "on_time_ticks": TICKS * AbrConfig().on_time_ticks}
ACK_LOSS_PCT, ACK_JITTER_MS = 2.0, 5.0                   # assumptions, no measured values
UPLOAD_MBPS, UPLOAD_FLOWS, UPLOAD_S = 10.0, 2, (5, 20)   # the upload line that the clients of a link share: an assumption too
UPLOAD_DELAY_MS, FREE_S = 10, 4                          # one way behind the line; no upload in clear time closer than this to an event


def servers(p: Plan, **settings) -> None:
    for x in p.topology["publishers"].values():
        x.update(settings)


def way_back(p: Plan, **settings) -> None:
    """On the last link of every client, towards the server"""
    for x in p.scenario["links"]:
        if x["to"] in p.topology["subscribers"]:
            x["reverse"] |= settings
            if "jitter_ms" in settings:                  # it is cut at three deviations, and the delay must be longer than that
                x["reverse"]["delay_ms"] = max(x["reverse"]["delay_ms"], round(3 * settings["jitter_ms"]) + 1)


def upload_times(p: Plan, seed: int) -> list[tuple[float, float]]:
    """In turn during an event and in the clear time after one; where nothing is planned, 4 to 6 at drawn times"""
    rng = random.Random(f"upload-{p.name}-{seed}")
    slots = sorted((e["start_s"], e["end_s"]) for e in (*p.expect, *p.info.get("open", [])) if e["event"] != "calm")
    if not slots:
        return list(T.windows(rng, (4, 6), UPLOAD_S).values())
    out = []
    for i, (start, end) in enumerate(slots):
        if i % 2:
            start, end = end + FREE_S, (slots[i + 1][0] if i + 1 < len(slots) else T.LAST_S + T.GAP_S) - FREE_S
        seconds = min(T.between(rng, *UPLOAD_S), end - start)
        at = rng.uniform(start, end - seconds)
        out.append((at, at + seconds))
    return out


def upload(p: Plan, seed: int) -> None:
    """The clients of a link get a home router, and its line towards the server is slow. TCP uploads fill it:

        x1 - home-x1 - clients of x1           home-x1 -> x1 has a rate and a queue, x1 -> home-x1 has not
        in-x1 - x1     home-x1 - up-x1         the uploads go from up-x1 to in-x1

    The background traffic and `ctrl` do not use that line"""
    top, scn = p.topology, p.scenario
    times = upload_times(p, seed)
    for x in sorted({link["from"] for link in top["links"] if link["to"] in top["subscribers"]} - {"r0"}):
        home, sender, receiver = f"home-{x}", f"up-{x}", f"in-{x}"
        for links in (top["links"], scn["links"]):
            for link in links:
                if link["from"] == x and link["to"] in top["subscribers"]:
                    link["from"] = home
        for e in scn["events"]:
            if e["type"] == "link" and e["from"] == x and e["to"] in top["subscribers"]:
                e["from"] = home
        top["routers"][home] = {"queue_metrics": {"enabled": True, "interval_ms": 25}}
        top["links"] += [{"from": x, "to": home}, {"from": home, "to": sender}, {"from": x, "to": receiver}]
        top["traffic"]["senders"].append({"id": sender})
        top["traffic"]["receivers"].append({"id": receiver})
        top["traffic"]["routes"][sender] = {"path": [sender, home, x, receiver]}
        far = {"delay_ms": UPLOAD_DELAY_MS}
        scn["links"] += [{"from": x, "to": home, "reverse": {"bandwidth_mbps": UPLOAD_MBPS}}, {"from": x, "to": receiver, "forward": far, "reverse": far}]
        scn["routers"][home] = {"egress": {x: queue("pfifo", UPLOAD_MBPS)}}
        scn["events"] += [{"at_s": round(a, 3), "type": "flow", "kind": "tcp", "id": f"upload{i + 1}-{x}", "route": sender,
                           "duration_s": round(b - a, 3), "cc": "cubic", "parallel": UPLOAD_FLOWS} for i, (a, b) in enumerate(times)]
    scn["events"].sort(key=lambda e: e["at_s"])
    p.info["uploads"] = [[round(a, 3), round(b, 3)] for a, b in times]


VERSIONS = {                                             # name -> the one thing that differs
    "reference": lambda p, seed: None,
    "reference2": lambda p, seed: None,
    "fps60": lambda p, seed: servers(p, fps=FPS, abr=FAST_ABR),
    "gop2s": lambda p, seed: servers(p, gop_ms=GOP_MS),
    "fixed": lambda p, seed: servers(p, abr={"mode": "fixed"}),
    "ackloss": lambda p, seed: way_back(p, loss_pct=ACK_LOSS_PCT),
    "ackjitter": lambda p, seed: way_back(p, jitter_ms=ACK_JITTER_MS, jitter_distribution="truncnormal", jitter_keep_order=True),
    "upload": upload}
LEFT_OUT = {("E9", "fixed")}                             # at top quality the link is full from the third wave to the end: who joins then never sees it empty


def plans(seed: int) -> list[Plan]:
    out = []
    for p in T.plans(FIRST_DRAW - 1 + seed):
        if p.info["scenario"] in KINDS:
            for version, change in VERSIONS.items():
                if (p.info["scenario"], version) in LEFT_OUT:
                    continue
                q = replace(copy.deepcopy(p), name=f"{p.name}-{version}")
                q.info.update(role="test", version=version, draw=FIRST_DRAW - 1 + seed)
                change(q, seed)
                out.append(q)
    return out

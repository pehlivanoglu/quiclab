"""Which clients are congested on the same link at the same moment (docs/design/grouping.md): the ground truth for grouping.

    .venv/bin/python -m evaluation.truth.groups RUN [RUN ...]
        # -> <RUN>/truth/congestion-links.csv (per client), congestion-groups.csv (per moment)

Who is congested and when comes from the congestion labels, where from the router's packet records; nothing comes from the
plan. Only the `network` parts of the labels count. The link that made each late frame late is found with the rule that
finds its cause (evaluation/truth/cause.py). A client is congested at one link at a time (rule of the scenarios), so each
part gets one link: that of most of its late frames. Otherwise the small queues left while a congestion drains look like a
second one. A group is all clients congested at the same link at that moment; a client can be a group of its own.
"""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from evaluation.truth import cause as K
from evaluation.truth import common as C

LINK_FIELDS = ("run_id", "client_id", "t_start", "t_end", "link")
GROUP_FIELDS = ("run_id", "t_start", "t_end", "link", "clients")


def link_of(t_start: float, t_end: float, frames: list[tuple[float, str]]) -> str:
    """The congested link of a client over one network part. frames: its late frames (time, link)"""
    return Counter(link for t, link in frames if t_start <= t < t_end).most_common(1)[0][0]


def groups_of(links: list[dict]) -> list[dict]:
    """The groups over time, one row per link and stretch of time with the same members"""
    edges = sorted({t for r in links for t in (r["t_start"], r["t_end"])})
    out, still = [], {}                                  # link -> its open row
    for a, b in zip(edges, edges[1:]):
        now: dict[str, list[str]] = {}
        for r in links:
            if r["t_start"] <= a and r["t_end"] >= b:
                now.setdefault(r["link"], []).append(r["client_id"])
        members = {link: ";".join(sorted(x)) for link, x in now.items()}
        still = {link: r for link, r in still.items() if members.get(link) == r["clients"]}
        for link, clients in members.items():
            if link in still:
                still[link]["t_end"] = b
            else:
                still[link] = {"t_start": a, "t_end": b, "link": link, "clients": clients}
                out.append(still[link])
    return out


def compute(run: Path) -> tuple[list[dict], list[dict]]:
    """(the congested link of every client over time, groups over time)"""
    run = Path(run)
    _, parts, frames = K.with_links(run)
    links = [{"run_id": run.name, "client_id": x["client_id"], "t_start": x["t_start"], "t_end": x["t_end"],
              "link": link_of(x["t_start"], x["t_end"], frames[x["client_id"]])} for x in parts if x["cause"] == "network"]
    return links, [{"run_id": run.name, **g} for g in groups_of(links)]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, help="output folder (one run only); default <RUN>/truth")
    a = ap.parse_args()
    if a.out and len(a.runs) > 1:
        ap.error("--out takes one run")
    for run in a.runs:
        out = a.out or run / "truth"
        links, groups = compute(run)
        C.write_csv(out / "congestion-links.csv", links, LINK_FIELDS)
        C.write_csv(out / "congestion-groups.csv", groups, GROUP_FIELDS)
        print(out)


if __name__ == "__main__":
    main()

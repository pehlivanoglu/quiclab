#!/usr/bin/env python3
"""Comparison of the QUIC smoke batch (smoke.sh): Q0, Q1a, Q1b, and a per-run summary (markdown on stdout).

    python3 simulation/quic/smoke_check.py <smoke dir>/out

FLAG (every report): picoquic's BBR is not mvfst's BBR.
"""
import csv
import filecmp
import json
import sys
from collections import Counter
from pathlib import Path

SKIP = {"sim/meta.json", "logs/quicsim.log"}   # wall time / RSS / host-dependent lines


def files(run: Path) -> set:
    return {str(p.relative_to(run)) for p in run.rglob("*") if p.is_file()} - SKIP


def identical(a: Path, b: Path) -> tuple[bool, list]:
    fa, fb = files(a), files(b)
    diff = sorted(fa ^ fb)
    diff += [f for f in sorted(fa & fb) if not filecmp.cmp(a / f, b / f, shallow=False)]
    return not diff, diff


def rows(p: Path) -> list:
    return list(csv.DictReader(p.open())) if p.exists() else []


def summary(run: Path) -> dict:
    meta = json.loads((run / "sim" / "meta.json").read_text()) if (run / "sim" / "meta.json").exists() else {}
    plan = (run / "sim" / "plan.txt").read_text().splitlines()
    dur = next(float(kv.split("=")[1]) for ln in plan if ln.startswith("run ") for kv in ln.split() if kv.startswith("duration_s="))
    pub = next((d for d in (run / "publishers").iterdir()), None) if (run / "publishers").exists() else None
    per = {}
    for pk in sorted(pub.glob("*-sent.csv")) if pub else []:
        sid = pk.name[:-len("-sent.csv")]
        sent, acks, owd = rows(pk), rows(pub / f"{sid}-acks.csv"), rows(pub / f"{sid}-owd.csv")
        cc = rows(pub / f"{sid}-cc.csv")
        fs, fr = rows(pub / f"{sid}-frames.csv"), rows(run / "clients" / f"{sid}-frames.csv")
        sizes = Counter(int(r["bytes"]) for r in sent)
        timed = sum(int(r["packets_timed"]) for r in owd)
        nsent = sum(int(r["packets_sent"]) for r in owd)
        mins = [int(r["owd_min_us"]) for r in owd if r["owd_min_us"]]
        phases = Counter(r["phase"] for r in acks)
        per[sid] = {"packets": len(sent), "size_max": max(sizes) if sizes else 0,
                    "share_full": round(sizes.get(max(sizes), 0) / len(sent), 3) if sent else 0,
                    "ack_rows": len(acks), "ack_rows_per_packet": round(len(acks) / len(sent), 3) if sent else None,
                    "owd_min_ms": round(min(mins) / 1e3, 3) if mins else None,
                    "owd_coverage": round(timed / nsent, 4) if nsent else None,
                    "phases": dict(phases), "app_limited_share": round(sum(r["app_limited"] == "1" for r in acks) / len(acks), 3) if acks else None,
                    "lost": cc[-1]["lost_packets"] if cc else None, "retx_bytes": cc[-1]["retx_bytes"] if cc else None,
                    "frames_sent": len(fs), "frames_received": len(fr)}
    return {"wall_s": meta.get("wall_s"), "peak_rss_mb": meta.get("peak_rss_mb"), "duration_s": dur,
            "wall_per_sim_s": round(meta["wall_s"] / dur, 3) if meta.get("wall_s") else None,
            "rss_mb": meta.get("peak_rss_mb"), "late_arrivals": meta.get("late_arrivals"),
            "gtq_health": meta.get("gtq_health"), "transport": meta.get("transport", {"kind": "tcp"}), "clients": per}


def main(argv: list[str]) -> None:
    out = Path(argv[0])
    Q, T = out / "quic-smoke", out / "tcp-smoke"
    print("# QUIC smoke check\n\nFLAG: picoquic's BBR is not mvfst's BBR.\n")
    print("## Q1a / Q1b / Q0\n")
    print("| check | runs | result | differing files |\n|---|---|---|---|")
    for name, a, b in [("Q1a repeat", "q-a", "q-b"), ("Q1b extra random variables", "q-a", "q-rvs"),
                       ("Q1b global routing", "q-a", "q-glob")]:
        if (Q / a).exists() and (Q / b).exists():
            ok, diff = identical(Q / a, Q / b)
            print(f"| {name} | {a} / {b} | {'identical' if ok else 'DIFFERENT'} | {', '.join(diff[:6])}{' ...' if len(diff) > 6 else ''} |")
    if (Q / "q-a").exists() and (Q / "q-notag").exists():
        pub = next((Q / "q-a" / "publishers").iterdir()).name
        diff = []
        for f in sorted((Q / "q-a" / "publishers" / pub).glob("*-pkts.csv")) + sorted((Q / "q-a" / "publishers" / pub).glob("*-sent.csv")):
            g = Q / "q-notag" / "publishers" / pub / f.name
            if not g.exists() or not filecmp.cmp(f, g, shallow=False):
                diff.append(f.name)
        print(f"| Q0 tag on the wire | q-a / q-notag (-pkts, -sent) | {'identical' if not diff else 'DIFFERENT'} | {', '.join(diff)} |")
    print("\n## Per run\n")
    for d in sorted(list(Q.glob("*")) + list(T.glob("*"))):
        if not (d / "sim").exists():
            continue
        s = summary(d)
        print(f"### {d.parent.name}/{d.name}: {s['transport']}\n")
        print(f"wall {s['wall_s']} s for {s['duration_s']} s simulated ({s['wall_per_sim_s']} s per simulated s), peak RSS "
              f"{s['rss_mb']} MB, late arrivals {s['late_arrivals']}; GT-Q health: {s['gtq_health']}\n")
        print("| client | packets | max size | share at max | ACK rows | ACK rows / packet | OWD min ms | OWD coverage | "
              "app-limited share | lost | retx bytes | frames sent / received | phases |")
        print("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for sid, c in s["clients"].items():
            print(f"| {sid} | {c['packets']} | {c['size_max']} | {c['share_full']} | {c['ack_rows']} | {c['ack_rows_per_packet']} | "
                  f"{c['owd_min_ms']} | {c['owd_coverage']} | {c['app_limited_share']} | {c['lost']} | {c['retx_bytes']} | "
                  f"{c['frames_sent']} / {c['frames_received']} | {c['phases']} |")
        print()


if __name__ == "__main__":
    main(sys.argv[1:])

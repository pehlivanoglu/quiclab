#!/usr/bin/env python3
"""quicsimq/quicsimq.cc = simulation/ns3/quicsim/quicsim.cc with the transport sections replaced (docs/design/simulation-quic.md).

    python3 simulation/quic/gen_quicsimq.py          # write quicsimq/quicsimq.cc
    python3 simulation/quic/gen_quicsimq.py --check  # exit 1 if quicsimq.cc differs from what quicsim.cc now gives

Every replacement must match exactly once, so a change to quicsim.cc in a replaced section fails loudly; any other
change to quicsim.cc is carried over by regenerating. quicsim.cc is only read.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "ns3" / "quicsim" / "quicsim.cc"
OUT = HERE / "quicsimq" / "quicsimq.cc"
PIECES = HERE / "quicsimq" / "gen"   # replacement texts, one file per piece


def piece(name: str) -> str:
    return (PIECES / name).read_text()


def generate() -> str:
    s = SRC.read_text()

    def rep(a: str, b: str) -> None:
        nonlocal s
        if s.count(a) != 1:
            sys.exit(f"gen_quicsimq: section not found exactly once in quicsim.cc: {a[:70]!r}")
        s = s.replace(a, b)

    def cut(start: str, stop: str, b: str) -> None:
        nonlocal s
        i, j = s.index(start), s.index(stop)
        if s.count(start) != 1 or s.count(stop) != 1 or j < i:
            sys.exit(f"gen_quicsimq: section {start[:50]!r} .. {stop[:50]!r} not unique")
        s = s[:i] + b + s[j:]

    rep(piece("header.old"), piece("header.new"))
    rep('#include "video.h"\n', '#include "video_quic.h"\n')
    rep(piece("bbrobs.old"), "")
    rep('  cmd.AddValue("out", "run folder to write", out);\n',
        '  cmd.AddValue("out", "run folder to write", out);\n' + piece("args.new"))
    rep("  RngSeedManager::SetRun(1);\n", "  RngSeedManager::SetRun(1);\n" + piece("seed.new"))
    cut('  // ── TCP (spec 4 "Transport"; constants tagged in docs/design/simulation.md)', "  // ── nodes and links", piece("tcp.new"))
    cut("  std::vector<std::unique_ptr<VideoFlow>> flows;", "  // ── background and stimuli", piece("video.new"))
    rep('std::cout << "quicsim done: simulated "',
        'std::cout << "quicsim done: transport quic " << qc.cc << " ack " << qc.ack << ", simulated "')
    return s


def main(argv: list[str]) -> None:
    s = generate()
    if "--check" in argv:
        if OUT.read_text() != s:
            sys.exit("quicsimq.cc differs from quicsim.cc + replacements: regenerate (gen_quicsimq.py)")
        print("quicsimq.cc matches quicsim.cc + replacements")
        return
    OUT.write_text(s)
    print(f"written {OUT}")


if __name__ == "__main__":
    main(sys.argv[1:])

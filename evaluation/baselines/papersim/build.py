#!/usr/bin/env python3
"""Build the paper-baseline QUIC simulator from the project's simulator, without touching it.

    python3 evaluation/baselines/papersim/build.py            # (re)build if any input changed
    python3 evaluation/baselines/papersim/build.py --check    # exit 1 if the binary is missing or stale

The program is generated on every build from simulation/quic/quicsimq/quicsimq.cc as it is now (read only), with
three additions (papersim_ext.h): several video servers, forced paths, TCP PPBP bursts. Every replacement must match
exactly once, so a change to quicsimq.cc in one of those places stops the build instead of drifting silently. All
other code (video sender, QUIC, queues, monitors, background) is the simulator's own: its headers are compiled from
the simulator's folder and the program links against the simulator's ns-3 / picoquic libraries, with the compiler
flags the simulator's own build uses (read from its build.ninja).

Outputs (this folder only): build/papersim.cc, build/papersim, build/stamp.json (hash of every input).
"""
import hashlib
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
QUICLAB = HERE.parents[2]
SIMQ = QUICLAB / "simulation" / "quic"
SRC = SIMQ / "quicsimq" / "quicsimq.cc"
# Headers are compiled through the ns-3 scratch link, as the simulator's own build does: video_quic.h finds the
# picoquic certificates from its own __FILE__, which must contain "/scratch/".
SCRATCH = SIMQ / "ns-3.48" / "scratch" / "quicsimq"
NINJA = SIMQ / "ns-3.48" / "cmake-cache" / "build.ninja"
LIB = SIMQ / "ns-3.48" / "build" / "lib"
OUT = HERE / "build"
BIN, GEN, STAMP = OUT / "papersim", OUT / "papersim.cc", OUT / "stamp.json"

# (old, new): each `old` must occur exactly once in quicsimq.cc
EDITS = [
    ('#include "video_quic.h"\n', '#include "video_quic.h"\n#include "papersim_ext.h"\n#include "tmix.h"\n'),
    # forced paths: static host routes ahead of nix-vector, only when the plan has path records
    ("  else stack.SetRoutingHelper(nix);\n",
     "  Ipv4ListRoutingHelper papersimList;\n  Ipv4StaticRoutingHelper papersimStatic;\n"
     "  if (!globalRouting && !ofType(\"path\").empty()) {\n"
     "    papersimList.Add(papersimStatic, 10);\n    papersimList.Add(nix, 0);\n"
     "    stack.SetRoutingHelper(papersimList);\n  } else if (!globalRouting) stack.SetRoutingHelper(nix);\n"),
    ("  const Time end = clk.epoch + Seconds(duration);\n",
     "  papersim::installPaths(net, ofType(\"path\"));\n  const Time end = clk.epoch + Seconds(duration);\n"),
    # several video servers: one server per videoparams record, each with its own clients
    ('  const Record& vp = *ofType("videoparams").at(0);\n',
     '  std::vector<std::unique_ptr<QFlow>> flows;\n'
     '  for (const Record* papersimVp : ofType("videoparams")) {\n  const Record& vp = *papersimVp;\n'),
    ("  std::vector<std::unique_ptr<QFlow>> flows;\n  const std::string pub = vp.str(\"pub\");\n",
     "  const std::string pub = vp.str(\"pub\");\n"),
    ("  auto server = CreateObject<QuicVideoServer>(qc, uint32_t(ofType(\"video\").size()) + 1);\n",
     "  uint32_t papersimClients = 0;\n"
     "  for (const Record* v : ofType(\"video\")) papersimClients += v->str(\"pub\") == pub;\n"
     "  auto server = CreateObject<QuicVideoServer>(qc, papersimClients + 1);\n"),
    ("  for (const Record* v : ofType(\"video\")) {\n    auto f = std::make_unique<QFlow>();\n",
     "  for (const Record* v : ofType(\"video\")) {\n    if (v->str(\"pub\") != pub) continue;\n"
     "    auto f = std::make_unique<QFlow>();\n"),
    ('    if (v->str("pub") != pub) throw std::runtime_error("one publisher expected");\n', ""),
    ("    flows.push_back(std::move(f));\n  }\n\n  // ── background and stimuli",
     "    flows.push_back(std::move(f));\n  }\n  }\n\n  // ── background and stimuli"),
    # Tmix TCP replay (Hayes-2020 background), installed after the other background sources
    ("  // ── link capacity changes",
     "  papersim::installTmix(net, ofType(\"tmix\"), out, clk.epoch, end);\n\n  // ── link capacity changes"),
    # TCP PPBP: same burst schedule as the UDP source, sent as one TCP connection per burst
    ("    auto src = CreateObject<BgSource>(c);\n",
     "    if (c.process == \"tcp-ppbp\") {\n"
     "      papersim::installTcpBursts(net.nodes.at(g->str(\"src\")), net.nodes.at(g->str(\"dst\")), c, port,\n"
     "                                 g->str(\"tcp_cc\"), uint32_t(g->i64(\"tcp_mss\", 1448)), end);\n"
     "      continue;\n    }\n    auto src = CreateObject<BgSource>(c);\n"),
]


def generate() -> str:
    s = SRC.read_text()
    for old, new in EDITS:
        n = s.count(old)
        if n != 1:
            sys.exit(f"papersim build: expected exactly one match in {SRC} (found {n}) for:\n{old[:200]}\n"
                     "The simulator changed here: adapt EDITS in evaluation/baselines/papersim/build.py.")
        s = s.replace(old, new)
    header = ("// GENERATED by evaluation/baselines/papersim/build.py from simulation/quic/quicsimq/quicsimq.cc. Do not edit.\n")
    return header + s


def ninja_vars() -> dict:
    """Compile and link settings of the simulator's own quicsimq target."""
    text = NINJA.read_text()
    obj = re.search(r"build \S*quicsimq\.cc\.o: .*?\n((?:  .*\n)+)", text)
    exe = re.search(r"build \S*ns3\.48-quicsimq-optimized: .*?\n((?:  .*\n)+)", text)
    if not obj or not exe:
        sys.exit(f"papersim build: quicsimq target not found in {NINJA}")
    get = lambda block, k: (re.search(rf"^  {k} = (.*)$", block, re.M) or [None, ""])[1]  # noqa: E731
    return {"defines": get(obj[1], "DEFINES"), "flags": get(obj[1], "FLAGS"), "includes": get(obj[1], "INCLUDES"),
            "libs": get(exe[1], "LINK_LIBRARIES"), "link_flags": get(exe[1], "LINK_FLAGS")}


def inputs() -> dict:
    """Hash of every input: simulator sources (through its symlinks), this folder's sources, the libraries."""
    h = {}
    for f in sorted(SRC.parent.rglob("*")):
        if f.is_file() and f.suffix in (".cc", ".h"):
            h[str(f.relative_to(SRC.parent))] = hashlib.sha256(f.read_bytes()).hexdigest()
    for f in (HERE / "build.py", HERE / "papersim_ext.h", HERE / "tmix.h"):
        h["papersim/" + f.name] = hashlib.sha256(f.read_bytes()).hexdigest()
    for f in sorted(LIB.glob("*.so")):
        h["lib/" + f.name] = hashlib.sha256(f.read_bytes()).hexdigest()
    h["build.ninja/quicsimq"] = hashlib.sha256(json.dumps(ninja_vars(), sort_keys=True).encode()).hexdigest()
    return h


def stamp_of(h: dict) -> str:
    return hashlib.sha256(json.dumps(h, sort_keys=True).encode()).hexdigest()[:16]


def current() -> bool:
    if not BIN.exists() or not STAMP.exists():
        return False
    return json.loads(STAMP.read_text()).get("stamp") == stamp_of(inputs())


def build() -> str:
    h = inputs()
    OUT.mkdir(exist_ok=True)
    GEN.write_text(generate())
    v = ninja_vars()
    cmd = ["c++", *shlex.split(v["defines"]), *shlex.split(v["flags"]), *shlex.split(v["includes"]),
           f"-I{HERE}", f"-I{SCRATCH}", "-c", str(GEN), "-o", str(OUT / "papersim.o")]
    subprocess.run(cmd, check=True, cwd=OUT)
    link = ["c++", *shlex.split(v["flags"]), *shlex.split(v["link_flags"]), str(OUT / "papersim.o"),
            "-o", str(BIN), *shlex.split(v["libs"]), "-lz"]   # -lz: tmix.h reads gzip cvec files
    subprocess.run(link, check=True, cwd=OUT)
    (OUT / "papersim.o").unlink()
    STAMP.write_text(json.dumps({"stamp": stamp_of(h), "inputs": h}, indent=1, sort_keys=True) + "\n")
    return stamp_of(h)


def ensure() -> str:
    """Build if stale; return the stamp."""
    return json.loads(STAMP.read_text())["stamp"] if current() else build()


if __name__ == "__main__":
    if "--check" in sys.argv[1:]:
        ok = current()
        print("papersim binary is current" if ok else "papersim binary missing or stale")
        sys.exit(0 if ok else 1)
    print("papersim stamp", ensure(), BIN)

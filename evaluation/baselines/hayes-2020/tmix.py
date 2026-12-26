"""Tmix connection vectors for the Hayes-2020 simulation background (papersim tmix records).

The paper's traces (third_party/combined_traces.tbz, footnote 12; tcvec format version 2, Weigle et al.) are converted
once into third_party/cvec/<trace>.cv.gz (one connection per line, start time dropped):
    S|C <mss_init> <mss_acc> <win_init> <win_acc> <n> d:b:w ...
d = 0 initiator -> acceptor, 1 back; b = ADU bytes; w = wait (s) after it (SEQ: before the next ADU starts once this one
was received; CONC: before the same side's next ADU).

Per run and link, `Pools.sample` draws connections without replacement from a trace chosen by the run seed ("each new
experiment run uses a different subset of the shuffled traces"; another trace once one is used up) until their bytes
give the requested average rate over the run, and gives each a uniform random start time ("session start times scaled ... and shuffled to remove
long term non-stationarity").
"""
import gzip
import random
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TBZ = HERE / "third_party" / "combined_traces.tbz"
CACHE = HERE / "third_party" / "cvec"


def _convert(lines):
    """tcvec v2 lines -> converted lines."""
    cur = None

    def flush():
        if cur and cur["adus"]:
            adus = " ".join(f"{d}:{b}:{w:g}" for d, b, w in cur["adus"])
            return f"{cur['type']} {cur['m'][0]} {cur['m'][1]} {cur['w'][0]} {cur['w'][1]} {len(cur['adus'])} {adus}\n"
        return None

    last = {}   # side -> index of its last ADU (CONC waits), or "seq"
    for raw in lines:
        p = raw.split()
        if not p or p[0].startswith("#"):
            continue
        k = p[0]
        if k in ("SEQ", "CONC"):
            out = flush()
            if out:
                yield out
            cur = {"type": "S" if k == "SEQ" else "C", "m": (1460, 1460), "w": (65535, 65535), "adus": []}
            last = {}
        elif cur is None:
            continue
        elif k == "m":
            cur["m"] = (int(p[1]), int(p[2]))
        elif k == "w":
            cur["w"] = (int(p[1]), int(p[2]))
        elif k in (">", "<", "c>", "c<"):
            d = 0 if k.endswith(">") else 1
            cur["adus"].append([d, int(p[1]), 0.0])
            last["seq" if len(k) == 1 else d] = len(cur["adus"]) - 1
        elif k in ("t", "t>", "t<"):
            key = "seq" if k == "t" else (0 if k == "t>" else 1)
            if key in last:
                cur["adus"][last[key]][2] = int(p[1]) / 1e6
    out = flush()
    if out:
        yield out


def convert_all() -> list[Path]:
    """Convert every trace in the archive once (idempotent)."""
    CACHE.mkdir(parents=True, exist_ok=True)
    done = []
    with tarfile.open(TBZ, "r:bz2") as tar:
        for m in tar:
            if not m.isfile():
                continue
            out = CACHE / (Path(m.name).stem + ".cv.gz")
            if not out.exists():
                tmp = out.with_suffix(".tmp")
                f = tar.extractfile(m)
                with gzip.open(tmp, "wt") as g:
                    for line in _convert(x.decode() for x in f):
                        g.write(line)
                tmp.rename(out)
            done.append(out)
    return sorted(done)


def traces() -> list[Path]:
    found = sorted(CACHE.glob("*.cv.gz"))
    return found or convert_all()


def conn_bytes(line: str) -> int:
    return sum(int(a.split(":")[1]) for a in line.split()[6:])


class Pool:
    """Connections of one trace, shuffled; drawn without replacement within one run."""

    def __init__(self, trace: Path, rng: random.Random):
        with gzip.open(trace, "rt") as g:
            self.lines = g.readlines()
        self.order = list(range(len(self.lines)))
        rng.shuffle(self.order)
        self.pos = 0
        self.name = trace.name


class Pools:
    """All traces of a run. Each link draws from one trace chosen by the run seed and moves on to another trace
    only when that one is used up; no connection is used twice in a run."""

    def __init__(self, seed: int):
        self.rng = random.Random(f"tmix/{seed}")
        self.paths = traces()
        self.loaded: dict[Path, Pool] = {}
        self.used: list[str] = []

    def _pool(self, exclude: set) -> Pool:
        left = [p for p in self.paths if p not in exclude]
        if not left:
            raise RuntimeError("every trace used up: lower the Tmix rate or the duration")
        p = left[self.rng.randrange(len(left))]
        if p not in self.loaded:
            self.loaded[p] = Pool(p, self.rng)
        return self.loaded[p]

    def sample(self, mbps: float, duration_s: float) -> list[str]:
        """Connections totalling mbps x duration (bytes, both directions), uniform start times, sorted."""
        target = mbps * 1e6 / 8 * duration_s
        got, out, tried = 0, [], set()
        pool = self._pool(tried)
        while got < target:
            if pool.pos >= len(pool.order):
                tried.add(next(p for p, q in self.loaded.items() if q is pool))
                pool = self._pool(tried)
                continue
            line = pool.lines[pool.order[pool.pos]]
            pool.pos += 1
            got += conn_bytes(line)
            out.append((self.rng.uniform(0, duration_s), line))
            if pool.name not in self.used:
                self.used.append(pool.name)
        out.sort()
        return [f"{t:.6f} {line}" for t, line in out]


def pools_for(seed: int) -> Pools:
    return Pools(seed)

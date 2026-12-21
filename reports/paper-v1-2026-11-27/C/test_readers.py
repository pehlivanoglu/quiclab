"""R1 / R3 of readers.py against errread3.RefineV (v1 / v1s): identical blocks after every event on real event lists."""
import json, pickle, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import readers as RD  # noqa: E402
import errread3 as V  # noqa: E402

def blocks(R):
    return sorted(sorted(b) for b in R.block.values() if b)

def check(n_runs=30):
    M = [json.loads(x) for x in (RD.NPRC / "refine" / "corr" / "build-rows.jsonl").read_text().splitlines() if x.strip()]
    M = [m for m in M if m["cfg"] == "a" and m["set"].startswith("emulation")][:n_runs]
    bad = 0
    for m in M:
        d = pickle.loads(Path(m["cache"]).read_bytes())
        for mode in ("v1", "v1s"):
            A = RD.Reader(d["clients"], 0.05, 0.05, 0.95, mode=mode)
            B = V.RefineV(d["clients"], 0.05, 0.05, 0.95, mode=mode)
            for mk in d["marks"]:
                A.add(*mk); B.add(*mk)
                if blocks(A) != blocks(B) or set(A.pending) != set(B.pending):
                    bad += 1
                    break
    return len(M), bad

if __name__ == "__main__":
    n, bad = check()
    print(f"{n} runs x 2 modes: {bad} differ")

#!/usr/bin/env python3
"""C14 table from scratchpad c14/rows.jsonl -> C14/c14-table.md, C14/c14-table.csv"""
import csv
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "S2C"), str(HERE.parent / "S2B")]
import s2creport as C  # noqa: E402
import s2breport as R  # noqa: E402

SCR = Path("/tmp/claude-1001/-home-ubuntu-Research-Repos-multirelay/b3b4d4fa-c4df-4d42-a092-054bbcc96886/scratchpad/c14")


def pseudo(r, key):
    x = r["rows"][key]
    return {"events": r["events"], "leaves": r["leaves"], "methods": {"m": x}}


def line(name, rs, key, L, Cv):
    ps = [pseudo(r, key) for r in rs if key in r["rows"]]
    if not ps:
        return
    m = R.metrics(ps, "m")
    a = C.ari_of(ps, "m")
    xs = [r["rows"][key] for r in rs]
    we = sum(x["wrong_end"] or 0 for x in xs)
    wd = sum(x["wrong_events"] or 0 for x in xs)
    st = {k: sum(x["stats"][k] for x in xs) for k in ("u1_cuts", "u2_na", "u2_moved_clients")}
    dl = sum(x.get("delayed", 0) for x in xs)
    pv = sum(x.get("prevented", 0) for x in xs)
    bc = sum(x.get("base_correct", x.get("correct_splits", 0)) for x in xs)
    ms = float(np.mean([(x["reader_ms"] or 0) + (x["merge_ms"] or 0) for x in xs]))
    L.append(f"| {name} | {key.replace('|', ' ')} | {R.f3(m['F1'])} | {R.f3(a['a'] if a else None)} | {m['exact']} / {m['leaves']} | {m['split']} | "
             f"{m['mixed']} | {m['outside']} | {we} | {wd} | {st['u1_cuts']} | {st['u2_moved_clients']} | "
             f"{'-' if key == 'v2' else f'{dl} / {pv} of {bc}'} | {ms:.3f} |")
    Cv.append([name, key, m["F1"], a["a"] if a else None, m["exact"], m["leaves"], m["split"], m["mixed"], m["outside"], we, wd,
               st["u1_cuts"], st["u2_moved_clients"], dl, pv, bc, ms])


def main():
    rows = [json.loads(x) for x in (SCR / "rows.jsonl").read_text().splitlines() if x.strip()]
    bad = [r for r in rows if "error" in r]
    rows = sorted([r for r in rows if "error" not in r], key=lambda r: (r["kind"], r["run"]))
    keys = list(rows[0]["rows"]) if rows else []
    L = ["**Every number below rests on few runs (6 emulation, 4 simulation): a go / no-go trial, not a result.**", "",
         f"Rows {len(rows)}, errors {len(bad)} {[b['run'] for b in bad]}. Simulation: frozen-detector event closes, z1 and sd1 "
         "GUESSED (C12 replay): preliminary.", "",
         "| run | variant | end F1 | ARI (a) | exact / true leaves | split leaves | mixed groups | clients outside | wrong merges "
         "end | wrong merges during run | U1 cuts | U2 clients set NA | correct v2 splits delayed / prevented | ms per event |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    Cv = []
    for r in rows:
        for k in keys:
            line(r["run"], [r], k, L, Cv)
        L.append("| | | | | | | | | | | | | | |")
    for name, kind in (("SUM emulation (6 runs)", "emu"), ("SUM simulation (4 runs)", "sim")):
        rs = [r for r in rows if r["kind"] == kind]
        for k in keys:
            line(name, rs, k, L, Cv)
        L.append("| | | | | | | | | | | | | | |")
    (HERE / "c14-table.md").write_text("\n".join(L) + "\n")
    with open(HERE / "c14-table.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["run", "variant", "end F1", "ARI a", "exact", "true leaves", "split", "mixed", "outside", "wrong end",
                    "wrong during", "u1 cuts", "u2 NA clients", "delayed", "prevented", "base correct splits", "ms per event"])
        w.writerows(Cv)
    print("\n".join(L))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""C11 Part 3: every new or changed code file (.py, .sh) under scripts/, tests/ and reports/ that is not committed,
one line each, with the files the frozen settings depend on marked.

    filelist.py -> ../C11-uncommitted-files.md

Not committed = untracked, or tracked with changes against HEAD (git, read only). reports/ is in .gitignore since an
uncommitted change of .gitignore, so its untracked files are found on disk. Dependencies: the files loaded when
shadow_v3.py, grouping_v2.py and the v3 event-list builder C/cbuild.py are imported and run (subprocess, sys.modules);
only files inside quiclab count.
"""
from __future__ import annotations

import ast
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
P1 = ROOT / "reports" / "paper-v1-2026-11-27"
OUT = P1 / "C11-uncommitted-files.md"
CODE = (".py", ".sh")
PATHS = [str(P1), str(P1 / "C7"), str(P1 / "C"), str(ROOT / "reports" / "npr-2026-11-17" / "incr" / "nprc"),
         str(ROOT / "reports" / "npr-2026-11-17" / "incr"), str(ROOT / "scripts"), str(ROOT / "reports"),
         str(ROOT / "reports" / "k5-contrib-2026-11-19"), str(ROOT / "reports" / "sets-low-threshold-2026-11-16"),
         str(ROOT / "reports" / "npr-step0-2026-11-17"), str(ROOT / "reports" / "npr-step0b-2026-11-17"), str(ROOT)]


def git(*a):
    return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, check=True).stdout


TRACE = {
    "D": "import sys; sys.path.insert(0, %r); import shadow_v3 as V; V.setup()",
    "G": "import sys; sys.path.insert(0, %r); import grouping_v2 as G, pickle, json; "
         "p = json.loads(open(%r).readline())['cache']; G.read_pickle(p)",
    "E": "import sys; sys.path.insert(0, %r); import cbuild; X = cbuild.patch(); import corr, r1, sim_groups, fa_split, "
         "evwin_lib, npr0, k5_contrib; import evwin as EV; EV.npr0b_mod(); import shadow_v3, shadow_v2_frozen",
}


def deps(key):
    """files inside quiclab loaded when the entry point is imported and run (subprocess; sys.modules at the end)"""
    code = TRACE[key] % ((str(ROOT / "scripts"),) if key == "D" else (str(P1), str(P1 / "C" / "build-rows.jsonl")) if key == "G"
                         else (str(P1 / "C"),))
    code += ("; import json as _j; print(_j.dumps([getattr(m, '__file__', None) for m in list(sys.modules.values())]))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(P1))
    files = __import__("json").loads(out.stdout.strip().splitlines()[-1])
    res = set()
    for f in files:
        if f and ".venv" not in f and Path(f).resolve().is_relative_to(ROOT):
            res.add(Path(f).resolve().relative_to(ROOT).as_posix())
    return res


def what(p):
    try:
        src = p.read_text(errors="replace")
        if p.suffix == ".py":
            doc = ast.get_docstring(ast.parse(src))
            if doc:
                return " ".join(doc.strip().splitlines()[0].split())[:160]
        for ln in src.splitlines()[:6]:
            ln = ln.strip()
            if ln.startswith("#") and not ln.startswith("#!"):
                return ln.lstrip("# ")[:160]
    except Exception:  # noqa: BLE001
        pass
    return "(no docstring)"


def main():
    tracked = set(git("ls-files").splitlines())
    st = {}
    for ln in git("status", "--porcelain", "--untracked-files=all").splitlines():
        code, path = ln[:2], ln[3:]
        st[path] = code.strip()
    files = {}
    for top in ("scripts", "tests"):
        for p in sorted((ROOT / top).rglob("*")):
            rel = p.relative_to(ROOT).as_posix()
            if p.suffix in CODE and "__pycache__" not in rel and rel in st:
                files[rel] = "new" if st[rel] == "??" else "changed"
    for p in sorted((ROOT / "reports").rglob("*")):
        rel = p.relative_to(ROOT).as_posix()
        if p.suffix not in CODE or "__pycache__" in rel or not p.is_file():
            continue
        if rel not in tracked:
            files[rel] = "new"
        elif rel in st:
            files[rel] = "changed"
    d_det, d_grp, d_bld = deps("D"), deps("G"), deps("E")
    by = defaultdict(list)
    for rel, kind in files.items():
        parts = rel.split("/")
        by["/".join(parts[:2]) if parts[0] != "reports" else "/".join(parts[:2])].append((rel, kind))
    L = ["# Uncommitted code files (C11 Part 3, 2026-11-27)", "",
         "Every code file (.py, .sh) under scripts/, tests/ and reports/ that is new (untracked) or changed against the last "
         f"commit ({git('log', '-1', '--format=%h %ci').strip()}). Data, CSV, pickle and report text files are left out. M "
         "(git status / ls-files, read only; nothing was committed).", "",
         "**Note for committing:** `.gitignore` has an uncommitted line `reports/`. Every new file under reports/ is "
         "therefore ignored: it needs `git add -f <file>` (or the line removed) to be committed. 548 files under reports/ "
         "are already tracked from earlier commits.", "",
         "Marks: **[D]** = imported (directly or indirectly) by `scripts/shadow_v3.py` (detector v3); **[G]** = by "
         "`reports/paper-v1-2026-11-27/grouping_v2.py` (grouping v2, its splitting and merge code and its `run` path); "
         "**[E]** = by the v3 event-list builder `reports/paper-v1-2026-11-27/C/cbuild.py` (the input of grouping v2). "
         "Found by importing and running each entry point in a subprocess and listing the loaded files inside quiclab (D: "
         "`shadow_v3.setup()`; G: `grouping_v2.read_pickle` on one event list; E: `cbuild.patch()` plus the modules its "
         "emulation and simulation builders import at call time).",
         "", f"Totals: {len(files)} files ({sum(1 for v in files.values() if v == 'new')} new, "
         f"{sum(1 for v in files.values() if v == 'changed')} changed); marked D: {len(d_det & set(files))}, G: "
         f"{len(d_grp & set(files))}, E: {len(d_bld & set(files))}.", ""]
    for grp in sorted(by):
        L += [f"## {grp}", ""]
        for rel, kind in sorted(by[grp]):
            m = "".join(t for t, s in (("D", d_det), ("G", d_grp), ("E", d_bld)) if rel in s)
            L.append(f"- `{rel}` ({kind}){f' **[{m}]**' if m else ''}: {what(ROOT / rel)}")
        L.append("")
    L += ["## Frozen-setting files that are already committed and unchanged", ""]
    for s, lab in ((d_det, "D"), (d_grp, "G"), (d_bld, "E")):
        same = sorted(x for x in s if x not in files)
        L.append(f"- [{lab}] {len(same)} files: " + (", ".join(f"`{x}`" for x in same) if same else "none"))
    L.append("")
    OUT.write_text("\n".join(L) + "\n")
    print(OUT, len(files), "files")


if __name__ == "__main__":
    main()

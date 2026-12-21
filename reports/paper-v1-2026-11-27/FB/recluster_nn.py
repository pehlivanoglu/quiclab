"""FB-3: nearest-neighbour clustering (n_voter 1, Chinese Whispers) from the stored model output, radius 0.2 and 0.4.
Runs under flowbot/.venv/bin/python -I. recluster.main unchanged, called with n_voter = 1.
    python -I recluster_nn.py   -> FB/out-r04/<run>.nn02.json, .nn04.json
"""
import glob
import os
import sys

sys.path.insert(0, "/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/FB")
import recluster as R  # noqa: E402

D = "/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/FB/out-r04"
for f in sorted(glob.glob(D + "/*.npz")):
    n = os.path.basename(f)[:-4]
    for th, tag in ((0.2, "nn02"), (0.4, "nn04")):
        R.main(f, th, f"{D}/{n}.{tag}.json", n_voter=1)
    print(n, flush=True)

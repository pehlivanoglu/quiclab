"""FBR answer item 6: the FlowBot paper's training yardsticks for a model on a set of triplet caches. Reading only.
Runs under a FlowBot venv (python -I). FlowBot's model class and loss unchanged.

    yardstick.py <model.pt> <fields: owd,rtt,slr,cwnd | owd,slr> <cache dir> [<cache dir> ...]

Paper (FlowBot, p.6): test loss 0.206 = 0.5 x 0.233 (positive) + 0.5 x 0.178 (negative), "corresponding to intra- and
inter-cluster distances of 0.525 and 0.907". From the loss (model.py:43-51; alpha = a^2 = 1, beta^2 = b^2 = 0.04, w 0.5):
positive = ReLU(d(a,p)^2 - 0.04), negative = ReLU(1 - min(d(a,n), d(p,n))^2); the paper's distances are the inverse of
the mean losses: intra = sqrt(positive + 0.04), inter = sqrt(1 - negative) (0.233 -> 0.522, 0.178 -> 0.907; checked).
Here: the same mean losses over every triplet of the caches (model in eval mode), the derived distances, and also the
directly measured mean Euclidean distances d(a,p) and min(d(a,n), d(p,n)).
"""
import glob
import json
import sys
import types

sys.path.insert(0, "/home/ubuntu/Research/Repos/multirelay/flowbot/src")
stub = types.ModuleType("models")
stub.Pipeline = type("Pipeline", (), {})
stub.MyTransformerEncoder = type("MyTransformerEncoder", (), {})
sys.modules["models"] = stub

import numpy as np  # noqa: E402
import torch  # noqa: E402
from siamese.indexed_sample_io import IndexedSampleIO  # noqa: E402
from siamese.model import AbsTripletLoss, MySiameseModel  # noqa: E402

ALL = ["owd", "rtt", "slr", "cwnd"]


def main(model_path, fields, dirs):
    fidx = [ALL.index(f) for f in fields.split(",")]
    o = torch.load(model_path, map_location="cpu")
    m = MySiameseModel(**o["params"])
    m.load_state_dict(o["state_dict"])
    m.eval()
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    m.to(dev)
    io = IndexedSampleIO(ALL, 300)
    io.load(dirs)
    trip = [t for v in io.triplet_index.values() for t in v]
    loss_f = AbsTripletLoss(w=0.5)
    acc = {"loss": 0.0, "neg": 0.0, "pos": 0.0, "d_ap": 0.0, "d_n": 0.0}
    n = 0
    B = 4096
    with torch.no_grad():
        for i in range(0, len(trip), B):
            chunk = trip[i:i + B]
            xs = [torch.tensor(np.stack([io.sample_data[r][ti][f][:, fidx] for r, ti, *fl in chunk for f in [fl[j]]]),
                               dtype=torch.float32).to(dev) for j in range(3)]
            y = [m(x.clone()) for x in xs]
            loss, neg, pos = loss_f(*y)
            k = len(chunk)
            acc["loss"] += float(loss) * k
            acc["neg"] += float(neg) * k
            acc["pos"] += float(pos) * k
            acc["d_ap"] += float((y[0] - y[1]).norm(dim=1).sum())
            acc["d_n"] += float(torch.minimum((y[0] - y[2]).norm(dim=1), (y[1] - y[2]).norm(dim=1)).sum())
            n += k
    r = {k: v / n for k, v in acc.items()}
    r["intra (paper way)"] = float(np.sqrt(r["pos"] + 0.04))
    r["inter (paper way)"] = float(np.sqrt(max(0.0, 1 - r["neg"])))
    r.update({"triplets": n, "caches": len(dirs), "model": model_path, "fields": fields})
    print(json.dumps(r))


if __name__ == "__main__":
    dirs = [d for p in sys.argv[3:] for d in sorted(glob.glob(p))]
    main(sys.argv[1], sys.argv[2], dirs)

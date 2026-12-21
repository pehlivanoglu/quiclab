"""FBR step 3 (the user starts it; GPU venv, python -I): train FlowBot's model on the prepared caches with FlowBot's own
pipeline, mode 'global' settings (the released final_model.pt has exactly these parameters, checked:
c_in 4, l_in 300, n_out 16, c_outs [64, 64], dropout 0, no batch norm, no local pooling, global average pooling,
remove_mean, loss abs_triplet; final_clean_pipeline.py:870-890), patience 5, max_epochs 20, batch size 64.
Train = WORK/train_* caches, validation = WORK/val_* caches (global_load tags; boundary [0, 1] each).
Seed: pytorch_lightning.seed_everything(0).

    <gpu venv>/bin/python -I train.py [--max-epochs N] [--dry]   -> WORK/model/fbr_model.pt, WORK/model/train.json
"""
import json
import os
import sys
import time
import types

sys.path.insert(0, "/home/ubuntu/Research/Repos/multirelay/flowbot/src")
stub = types.ModuleType("models")
stub.Pipeline = type("Pipeline", (), {})
stub.MyTransformerEncoder = type("MyTransformerEncoder", (), {})
sys.modules["models"] = stub

import pytorch_lightning as pl  # noqa: E402
import torch  # noqa: E402
from final_clean_pipeline import FinalCleanPipeline  # noqa: E402

WORK = os.environ.get("FBR_WORK", "/home/ubuntu/Research/Repos/multirelay/fbr-work")
PARAMS = {"c_in": 4, "l_in": 300, "n_out": 16, "c_outs": [64, 64], "dropout": 0.0, "use_batch_norm": False,
          "use_local_pooling": False, "use_global_avg_pooling": True, "remove_mean": True, "loss_mode": "abs_triplet"}


class EpochLog(pl.Callback):
    """records the epoch metrics and saves the weights after every epoch (for the per-epoch yardsticks on the test
    runs, S2 answer item 6c); does not change training."""
    def __init__(self, path, params):
        self.path, self.params, self.rows = path, params, []

    def on_validation_epoch_end(self, trainer, module):
        if trainer.sanity_checking:
            return
        m = {k: float(v) for k, v in trainer.callback_metrics.items()}
        self.rows.append({"epoch": trainer.current_epoch, **m})
        os.makedirs(self.path, exist_ok=True)
        torch.save({"params": self.params, "state_dict": module.state_dict()},
                   os.path.join(self.path, f"epoch{trainer.current_epoch:02d}.pt"))


def main():
    a = sys.argv[1:]
    max_epochs = int(a[a.index("--max-epochs") + 1]) if "--max-epochs" in a else 20
    # --fields owd,slr: FlowBot's own field_indices option (final_clean_pipeline.py:820, global_load); the paper names
    # OWD and SLR as the model inputs. Default: all four, as the released model.
    names = a[a.index("--fields") + 1].split(",") if "--fields" in a else ["owd", "rtt", "slr", "cwnd"]
    allf = ["owd", "rtt", "slr", "cwnd"]
    fidx = None if names == allf else [allf.index(n) for n in names]
    params = dict(PARAMS, c_in=len(names))
    tag = a[a.index("--tag") + 1] if "--tag" in a else "fbr_model"
    pl.seed_everything(0)
    os.makedirs(os.path.join(WORK, "model"), exist_ok=True)
    os.chdir(WORK)
    t0 = time.time()
    cp = FinalCleanPipeline(300, ["owd", "rtt", "slr", "cwnd"], WORK)
    cp.global_load(["train_", "val_"], [0, 1], [0, 1], 64, split_on="run", field_indices=fidx)
    t1 = time.time()
    cp.set_model(**params)
    log = EpochLog(os.path.join(WORK, "model", f"ckpt-{tag}"), params)
    _Trainer = pl.Trainer

    class TrainerWithLog(_Trainer):      # FlowBot's train() builds the Trainer; only our logging callback is appended
        def __init__(self, *args, **kw):
            kw["callbacks"] = list(kw.get("callbacks") or []) + [log]
            super().__init__(*args, **kw)
    pl.Trainer = TrainerWithLog
    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()
    cp.train(5, max_epochs, dry_run="--dry" in a)
    pl.Trainer = _Trainer
    t2 = time.time()
    out = os.path.join(WORK, "model", f"{tag}.pt")
    if "--dry" not in a:
        cp.save_model(path=out, params=params)
    info = {"device": cp.device, "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
            "load_s": round(t1 - t0, 1), "train_s": round(t2 - t1, 1), "max_epochs": max_epochs, "fields": names,
            "epochs_run": getattr(cp.trainer, "current_epoch", None),
            "val_loss": float(cp.trainer.callback_metrics.get("val_loss", float("nan"))) if not "--dry" in a else None,
            "epochs": log.rows,
            "gpu_peak_mb": round(torch.cuda.max_memory_allocated() / 1e6, 1) if torch.cuda.is_available() else None,
            "n_train": len(cp.loader.loaders[0].dataset), "n_val": len(cp.loader.loaders[1].dataset), "model": out}
    json.dump(info, open(os.path.join(WORK, "model", f"{tag}.json"), "w"), indent=1)
    print(info)


if __name__ == "__main__":
    main()

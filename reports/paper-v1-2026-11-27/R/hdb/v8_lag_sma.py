"""Compare two trajectory distances with identical lag search, peak and marks."""
import csv
import json
from functools import partial
from multiprocessing import Pool
from v8_lag_full import replay, inventory, groups, G, OUT
from v8_lag_single import compare

if __name__ == "__main__":
    jobs = sorted(inventory(),key=lambda job:"n1000" not in job[1]["run"])
    with Pool(8) as pool:
        scores = dict(pool.imap_unordered(partial(replay,slope=True),jobs))
    assert len(scores) == 328
    records = []
    for title,rows in groups():
        for row in rows:
            name = row["run"]
            row["methods"]["False"] = json.loads((OUT/"v8-lag-full"/(name+".json")).read_text())
            row["methods"]["True"] = scores[name]
        def record(level,name,subset):
            values = compare(subset,title=="Hayes")
            fields = {key.replace("_false","_nstd").replace("_true","_sma"):v for key,v in values.items()}
            records.append(dict(level=level,dataset=title,name=name,runs=len(subset),**fields))
        record("summary",title,rows)
        if title in ("Emulation","Simulation","FlowBot","Hayes"):
            configs = {}
            for row in rows:
                record("run",row["run"],[row])
                configs.setdefault(G.CF.cfg_of(row["run"]),[]).append(row)
            for name,subset in configs.items():
                record("configuration",name,subset)
    with open("v8-lag-sma.csv","w") as f:
        w = csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for row in records for k in row)))
        w.writeheader()
        w.writerows(records)

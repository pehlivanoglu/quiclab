"""Paired V8 lag replay. Report run, configuration and scenario scores."""
import csv
import json
from functools import partial
from multiprocessing import Pool
import numpy as np
from v8_lag_full import replay, inventory, groups, G, OUT

def compare(rows, hayes):
    values = []
    for setting in ("False", "True"):
        if hayes:
            scores = [row["methods"][setting] for row in rows]
            result = {key: np.mean([s["stim"][key] for s in scores]) for key in ("recall","specificity","F1")}
            result["set_held"] = np.mean([s["set_held"] for s in scores])
        else:
            configs = G.grp(rows, setting)
            result = {key: G.mean_of(configs,key)[0] for key in ("ARI","F1","exact","ex1","ex3","ungrouped_end")}
        values.append(result)
    return {key+suffix:value for suffix,result in zip(("_false","_true"),values) for key,value in result.items()}

if __name__ == "__main__":
    jobs=sorted(inventory(), key=lambda j:"n1000" not in j[1]["run"])
    with Pool(8) as pool:
        updated=dict(pool.imap_unordered(partial(replay,allow_single_cluster=True),jobs))
    assert len(updated)==328
    records=[]
    for title,rows in groups():
        for r in rows:
            name=r["run"]
            r["methods"]["False"]=json.loads((OUT/"v8-lag-full"/(name+".json")).read_text())
            r["methods"]["True"]=updated[name]
        def add(level,name,subset):
            records.append(dict(level=level,dataset=title,name=name,runs=len(subset),**compare(subset,title=="Hayes")))
        add("summary",title,rows)
        if title in ("Hayes","Emulation","FlowBot","Simulation"):
            configs={}
            for r in rows:
                add("run",r["run"],[r])
                configs.setdefault(G.CF.cfg_of(r["run"]),[]).append(r)
            for name,subset in configs.items():
                add("configuration",name,subset)
    assert sum(r["level"]=="run" for r in records)==328
    with open("v8-lag-single.csv","w") as f:
        writer=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in records for k in r)))
        writer.writeheader()
        writer.writerows(records)

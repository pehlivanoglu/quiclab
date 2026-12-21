"""Repeat 100k sparse probes under comparable CPU placement and load."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import json
import csv
from vectors import OUT,Q


def probe(arg):
    k,cpu=arg
    r=subprocess.run(["taskset","-c",str(cpu),sys.executable,"vector_bench.py","100000",str(k)],text=True,capture_output=True)
    if r.returncode==-27:
        return [k,cpu,"CPU limit",30,None,None]
    if r.returncode:
        raise RuntimeError(r.stderr)
    n,k,status,secs,_,count,mem=json.loads(r.stdout)
    return [k,cpu,status,secs,count,mem]


if __name__=="__main__":
    with ThreadPoolExecutor(4) as pool,(OUT/"repeat.csv").open("w") as f:
        w=csv.writer(f)
        w.writerow(["rep","method","cpu","status","seconds","edges","peak_mib"])
        for rep in range(3):
            tasks=[(k,2*((j+rep)%4)) for j,k in enumerate([8,19,20,21])]
            for row in pool.map(probe,tasks):
                print(rep,row,flush=True)
                w.writerow([rep,*row])
            f.flush()
    (Q.HERE/"vectors-repeat.csv").write_text((OUT/"repeat.csv").read_text())

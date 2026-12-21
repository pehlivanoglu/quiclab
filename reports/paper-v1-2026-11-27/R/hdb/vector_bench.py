"""Fixed five-event single-thread scaling probe. One isolated process per cell."""
import sys
import os
import csv
import json
import resource
import subprocess
from concurrent.futures import ThreadPoolExecutor
from time import process_time
from vector_sparse import *
from threadpoolctl import threadpool_limits,threadpool_info


def synthetic(n):
    rng=np.random.default_rng(861)
    g=n//50
    ids=rng.permutation(np.arange(n)//50)
    history=[]
    ticks=np.arange(20)
    for e in range(5):
        active=(rng.random(g)<.4)|(e==0)
        mu=rng.uniform(3,16,(g,1))
        height=rng.uniform(8,110,(g,1))*active[:,None]
        shape=height*np.exp(-.5*((ticks-mu)/rng.uniform(2,6,(g,1)))**2)
        x=np.maximum(0,shape[ids]+rng.normal(0,1,(n,20))).astype('f')
        history.append((x,active[ids].astype(np.int8)))
    return history


def cell(n,k):
    assert len(os.sched_getaffinity(0))==1
    hist=History(n)
    edges=[]
    data=synthetic(n)
    for x,m in data[:-1]:
        hist.add(x,m)
        if k==8:
            edges.append(edgehistory(hist))
    cluster(np.random.default_rng(5).normal(size=(30,3)))
    assert all(t["num_threads"]==1 for t in threadpool_info())
    import signal
    signal.setitimer(signal.ITIMER_PROF,30.)
    start=process_time()
    hist.add(*data[-1])
    if k in (8,19,20,21):
        if k==8:
            edges.append(edgehistory(hist))
        y,count,search,dist,fit=sparsefit(hist,k,edges)
        feature=None
    else:
        X=hist.feature(k)
        feature=process_time()-start
        y=cluster(X)
        count=None
    elapsed=process_time()-start
    signal.setitimer(signal.ITIMER_PROF,0.)
    assert len(y)==n
    print(json.dumps([n,k,"ok",elapsed,feature,count,resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024]))


def worker(args):
    n,k,cpu=args
    p=OUT/f"bench-{n}-{k}.json"
    if p.exists():
        return
    sub=subprocess.run(["taskset","-c",str(cpu),sys.executable,__file__,str(n),str(k)],text=True,capture_output=True)
    if sub.returncode==-27:
        data=[n,k,"CPU limit",30,None,None,None]
    elif sub.returncode:
        raise RuntimeError((n,k,sub.returncode,sub.stderr[-800:]))
    else:
        data=json.loads(sub.stdout)
    p.write_text(json.dumps(data))
    print(data,flush=True)


def lane(cpu,keys):
    for n in (1000,10000,100000):
        for k in keys:
            worker((n,k,cpu))


if __name__=="__main__":
    if len(sys.argv)>1:
        with threadpool_limits(limits=1):
            cell(*map(int,sys.argv[1:]))
    else:
        with ThreadPoolExecutor(5) as pool:
            tasks=[pool.submit(lane,2*i,keys) for i,keys in enumerate([[8,19,20,21],[1,5,9,13,17],[2,6,10,14],[3,7,11,15],[4,12,16,18]])]
            for t in tasks:
                t.result()

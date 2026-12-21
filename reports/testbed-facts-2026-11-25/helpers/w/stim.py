import csv,sys,statistics as st,collections as C,os
S=sys.argv[1]
def f(a): 
    a=sorted(a); return (round(a[0],3),round(st.median(a),3),round(a[-1],3),len(a)) if a else None
for grp in ['dev','heldout']:
    runs=[l.strip() for l in open(f'{S}/{grp}-runs.txt') if l.strip()]
    hdr=C.Counter(); kinds=C.Counter(); u=C.Counter(); d=C.Counter(); cr=C.Counter(); src=C.Counter(); cell=C.Counter()
    gaps=[]; gaps_any=[]; first=[]; n=[]; bytype=C.defaultdict(C.Counter); miss=0
    for r in runs:
        p=os.path.join(r,'v3-stimuli.csv')
        if not os.path.exists(p): miss+=1; continue
        rows=list(csv.DictReader(open(p))); hdr[tuple(rows[0].keys()) if rows else ()]+=1
        n.append(len(rows))
        typ=os.path.basename(r).split('-')[2]
        for x in rows:
            kinds[(x.get('kind'),x.get('stimulus_type'))]+=1; u[x.get('u_nominal')]+=1; d[x.get('d')]+=1
            cr[x.get('capacity_ratio')]+=1; src[x.get('source')]+=1
            bytype[typ][(x.get('kind'),x.get('u_nominal'),x.get('d'))]+=1
        # episodes: merge rows by identical start (one event cell may hit several hops)
        ev=sorted({(float(x['start']),float(x['end'])) for x in rows})
        if ev: first.append(ev[0][0])
        # gap between consecutive events (start_next - max end so far), overall
        mx=None
        for s,e in ev:
            if mx is not None: gaps_any.append(s-mx)
            mx=e if mx is None else max(mx,e)
        byhop=C.defaultdict(list)
        for x in rows: byhop[x['hop']].append((float(x['start']),float(x['end'])))
        for h,l in byhop.items():
            l.sort()
            for a,b in zip(l,l[1:]): gaps.append(b[0]-a[1])
    print('=====',grp,'missing',miss,'headers',len(hdr))
    for h in hdr: print(' hdr',h)
    print('kinds',dict(kinds)); print('u',dict(u)); print('d',dict(d)); print('cap_ratio',dict(cr)); print('source',dict(src))
    print('rows/run',f(n)); print('first start',f(first)); print('gap any (start - prev max end)',f(gaps_any)); print('gap same hop',f(gaps))
    for t,c in sorted(bytype.items()): print(' ',t,dict(c))

import csv,sys,statistics as st,collections as C,os
S=sys.argv[1]
def f(a):
    a=sorted(a); return (round(a[0],2),round(st.median(a),2),round(a[-1],2),len(a)) if a else None
for grp in ['dev','heldout']:
    runs=[l.strip() for l in open(f'{S}/{grp}-runs.txt') if l.strip()]
    g=C.defaultdict(list); hg=C.defaultdict(list); allg=[]; tail=[]; cells=C.Counter(); targets=C.Counter(); pnv=[]; tot=[]
    for r in runs:
        typ=os.path.basename(r).split('-')[2]
        rows=list(csv.DictReader(open(os.path.join(r,'v3-stimuli.csv'))))
        for x in rows: cells[x['cell'].split('@')[0]]+=1; pnv.append(float(x['planned_nonvideo'] or 'nan')); tot.append(float(x['total_load'] or 'nan'))
        ev=sorted((float(x['start']),float(x['end'])) for x in rows)
        cl=[]
        for s,e in ev:
            if cl and s<=cl[-1][1]: cl[-1][1]=max(cl[-1][1],e)
            else: cl.append([s,e])
        for a,b in zip(cl,cl[1:]): g[typ].append(b[0]-a[1]); allg.append(b[0]-a[1])
        bh=C.defaultdict(list)
        for x in rows: bh[x['hop']].append((float(x['start']),float(x['end'])))
        for h,l in bh.items():
            l.sort(); hg[typ]+= [b[0]-a[1] for a,b in zip(l,l[1:])]
        import json; dur=json.load(open(os.path.join(r,'v3-plan.json')))['duration_s']; tail.append(dur-cl[-1][1])
    print('==',grp,'gap between overlapping-merged episodes',f(allg),'tail',f(tail))
    for t,v in sorted(g.items()): print('  ',t,'merged',f(v),'samehop',f(hg[t]))
    print('  cells',dict(cells)); print('  planned_nonvideo',f([v for v in pnv if v==v]),'total_load',f([v for v in tot if v==v]))

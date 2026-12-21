"""Factor effects on detection and grouping from R/pcfg.csv (read only, emulation rows).
Each factor: matched groups (configs identical except that factor); per level mean over configs
and mean paired delta vs the reference level inside the same groups."""
import csv, re, collections, statistics as st, sys
R = list(csv.DictReader(open('pcfg.csv')))
R = [x for x in R if x['environment'] == 'emulation']
D = {x['name']: x for x in R}
MET = [('d_new_alarm','onset R'),('d_alarm_on','alarm-on R'),('d_P_C','P(C)'),('d_ton50','ton50 ms'),('d_FA_C','FA/h'),
       ('g_F1','grp F1'),('g_exact','grp exact')]
THR = {'d_new_alarm':.05,'d_alarm_on':.05,'d_P_C':.02,'d_ton50':40,'d_FA_C':1.0,'g_F1':.05,'g_exact':.10}
def f(x, k):
    try: return float(x[k])
    except: return None
QS = ['pfifo','codel','pie','red','fq_codel','mixab']
def qsplit(n):
    for q in QS:
        if n.endswith('-'+q): return n[:-len(q)-1], q
    return n, None
# default-baseline map for single-change families
def baseline(n):
    b, q = qsplit(n)
    if b.startswith('v4-M-') or b.startswith('v4-T2-') or b.startswith('v4-I1-sburst') or b.startswith('v4-X5'):
        return 'v4-A2-sburst-def-'+q
    if b.startswith('v3-M') or b.startswith('v3-C3a'): return 'v3-C2-sburst-s030u070-'+q
    return None
FACT = {}
def add(name, rx, ref=None, extra_default=None, key_extra=None):
    FACT[name] = (re.compile(rx), ref, extra_default)
add('queue', r'$^')       # special
groups = collections.OrderedDict()
def addgrp(fac, key, lvl, nm):
    if nm in D: groups.setdefault((fac,key),{})[lvl]=nm
# queue
for n,x in D.items():
    b,q = qsplit(n)
    if q: addgrp('AQM', b, q, n)
# controller
CP = {'v4-C1-sburst-copa':'v4-A2-sburst-def','v4-C1-hhier-copa':'v4-A4-hhier-def','v4-C1-hindep-copa':'v4-A5-hindep-def',
      'v4-C1-stcp-copa':'v4-A3-stcp-def','v4-C1-sramp-copa':'v4-A3-sramp-def','v4-C1-amixed-copa':'v4-A7-amixed-def',
      'v4-C1-calm-copa-def':'v4-A1-calm-base','v3-M13-sburst-copa':'v3-C2-sburst-s030u070',
      'v4-C1-smild-copa-u105':'v4-T3-smild-u105','v4-C1-smild-copa-u110':'v4-T3-smild-u110','v4-C1-smild-copa-u115':'v4-T3-smild-u115',
      'v4-C1-sjoin-copa':'v4-A3-sjoin-def','v4-C1-calm-copa-ext':'v4-T1-dclean-ext'}
for n in D:
    b,q = qsplit(n)
    if b in CP: addgrp('CCA', CP[b]+'|'+q, 'Copa', n); addgrp('CCA', CP[b]+'|'+q, 'BBR', CP[b]+'-'+q)
    if '-copa-' in b and re.search(r'-b\d+-(on|off)',b):
        addgrp('CCA', b.replace('-copa-','-X-')+'|'+q, 'Copa', n)
        o=n.replace('-copa-','-bbr-'); addgrp('CCA', b.replace('-copa-','-X-')+'|'+q, 'BBR', o)
# sender buffer / adaptation
for n in D:
    m = re.search(r'-(bbr|copa)-b(\d+)-(on|off)', n)
    if m:
        lvl = f'b{m.group(2)}-{m.group(3)}'
        key = n.replace(m.group(0), '-'+m.group(1)+'-BX')
        addgrp('sender queue b / adaptation', key, lvl, n)
# generic token factors against default baseline
TOK = [('base RTT', r'rtt(?:x05|wide|x4)'), ('jitter', r'jit(?:fwd|rev|\d+)'), ('background traffic mode', r'bg(?:bursty|mix)'),
       ('bottleneck capacity (bw)', r'bw4x\d+'), ('frame rate', r'fps\d+'), ('router queue limit q', r'q(?:100|300)'),
       ('GOP length', r'gop\d+'), ('I/P ratio', r'ip(?:\d+|1p2)'), ('video share hs', r'hs\d+'),
       ('cap drop', r'capdrop'), ('stagger', r'stag'), ('stress', r'stress'), ('sparse', r'ssparse')]
for fac, rx in TOK:
    for n in D:
        b,q = qsplit(n)
        m = re.search(r'-('+rx+')(?=-|$)', b)
        if not m: continue
        # strip m<N>- prefixes
        key = re.sub(r'-m\d+-','-', b.replace(m.group(0),'-X'))
        key = key.replace('-m10-','-')
        lvl = m.group(1)
        bl = baseline(n)
        grp = (fac, 'M|'+('v3' if b.startswith('v3') else 'v4')+'|'+q)
        groups.setdefault(grp,{})['default']=bl if bl in D else None
        groups[grp][lvl]=n
for k,v in groups.items():
    for lv in [l for l,nm in v.items() if nm is None]: del v[lv]
# scalar families
def fam(fac, key, pairs):
    for lvl,nm in pairs: addgrp(fac,key,lvl,nm)
for q in ['pfifo','codel']:
    fam('clients per bottleneck (n)', 'G1|'+q, [(f'n{n}', f'v4-G1-sburst-n{n}-{q}') for n in (4,8,16,24,40)])
    fam('RTT/wide hs (offered load U)', 'T3|'+q, [('U0.5(def)', f'v4-A2-sburst-def-{q}')])
for q in ['pfifo','codel','pie','red','fq_codel']:
    fam('mild overload u', 'smild|'+q, [(l, f'v4-T3-smild-{l}-{q}') for l in ('u105','u110','u115')])
for q in ['pfifo','codel']:
    fam('mild overload u (Copa)', 'smildc|'+q, [(l, f'v4-C1-smild-copa-{l}-{q}') for l in ('u105','u110','u115')])
    fam('hconc share f', 'N4|'+q, [(f'f{l}', f'v4-N4-hconc-f{l}-{q}') for l in ('000','025','050','100')])
    fam('chain position', 'E4|'+q, [(l, f'v4-E4-sburst-chain-{l}-{q}') for l in ('first','mid','last')])
    fam('GOP (burst)', 'E1|'+q, [(l, f'v4-E1-sburst-{l}-{q}') for l in ('gop500','gop2000')])
    fam('GOP (hier)', 'E2|'+q, [(l, f'v4-E2-hhier-{l}-{q}') for l in ('gop500','gop2000')])
# load/share grid v3-C1a calm
for q in ['pfifo','codel']:
    fam('calm share s / load U', 'C1a|'+q, [(f's{s}u{u}', f'v3-C1a-calm-s{s}u{u}-{q}') for s in ('010','030','065') for u in ('050','070','085')])
    fam('sburst share s', 'C3a|'+q, [('s010',f'v3-C3a-sburst-s010u070-{q}'),('s030',f'v3-C2-sburst-s030u070-{q}'),('s065',f'v3-C3a-sburst-s065u070-{q}')])
# topology on calm and on events
for q in ['pfifo','codel']:
    fam('topology (calm A1)', 'A1calm|'+q, [(t, f'v4-A1-calm-{t}-{q}') for t in ('base','access','split4l','par4','unevenl')])
# scenario family (sburst/hhier/hindep/hshift/huneven/llong ...) default topology/queue
for q in ['pfifo','codel','pie','red','fq_codel']:
    fam('event family (A-series)', 'A|'+q, [(l, f'v4-{a}-{l}-def-{q}') for a,l in [('A2','sburst'),('A3','stcp'),('A3','sramp'),('A3','sjoin'),('A4','hhier'),('A5','hindep'),('A6','huneven'),('A7','amixed'),('A8','llong2'),('N1','hshift'),('N3','hchurn'),('N5','hsparse'),('N7','hjoin')]])
for q in ['pfifo']:
    fam('BDP (TEACUP bottleneck buffer)', 'L8|'+q, [(l, f'v4-L8-hytb-{l}-{q}') for l in ('bdp05','bdp1','bdp2')])
# ---------- compute
def mean(v): v=[a for a in v if a is not None]; return sum(v)/len(v) if v else None
def fmt(v,k): 
    if v is None: return '–'
    return f'{v:.0f}' if k=='d_ton50' else (f'{v:.2f}' if k=='d_FA_C' else f'{v:.3f}')
out=[]
byfac=collections.OrderedDict()
for (fac,key),lv in groups.items():
    if len(lv)>=2: byfac.setdefault(fac,[]).append((key,lv))
summary=[]
for fac,gl in byfac.items():
    levels=[]
    for _,lv in gl:
        for l in lv:
            if l not in levels: levels.append(l)
    # reference = first level of the first group
    ref = {'AQM':'pfifo','CCA':'BBR'}.get(fac, None)
    if ref is None:
        ref = 'default' if any('default' in lv for _,lv in gl) else gl[0][1].__iter__().__next__()
    out.append(f'\n### {fac}  (reference level: {ref}; {len(gl)} matched group(s))\n')
    out.append('| level | configs | '+' | '.join(m[1] for m in MET)+' |')
    out.append('|---|---|'+'---|'*len(MET))
    flag=collections.defaultdict(list)
    for l in levels:
        nms=[lv[l] for _,lv in gl if l in lv]
        cells=[]
        for k,_ in MET:
            mu=mean([f(D[n],k) for n in nms])
            # paired delta vs ref
            ds=[]
            if l!=ref:
                for _,lv in gl:
                    if l in lv and ref in lv:
                        a,b=f(D[lv[l]],k),f(D[lv[ref]],k)
                        if a is not None and b is not None: ds.append(a-b)
            d=mean(ds)
            s=fmt(mu,k)
            if d is not None:
                s+=f' (Δ{d:+.2f})' if k in('d_ton50',) or k=='d_FA_C' else f' (Δ{d:+.3f})'
                s=s.replace('Δ+','Δ+')
                if abs(d)>=THR[k]: flag[l].append(k); s='**'+s+'**'
            cells.append(s)
        out.append(f'| {l}{" (ref)" if l==ref else ""} | {len(nms)} | '+' | '.join(cells)+' |')
    summary.append((fac,{l:v for l,v in flag.items()}))
open('factor-effects.md','w').write('# Factor effects (emulation, from pcfg.csv)\n\nΔ = mean paired difference vs the reference level inside matched groups (configs identical except that factor); bold = |Δ| over threshold ('+', '.join(f'{k} {v}' for k,v in THR.items())+'). Means are over configurations. Metrics: detection (alarm-on R, P rule C, ton50, FA per CLEAR flow-hour), grouping (F1, exact; multi-leaf configs only).\n'+'\n'.join(out)+'\n')
for fac,fl in summary: print(fac, fl)

# marginal tables (confounded, config means) for structural columns
def marg(col):
    g=collections.OrderedDict()
    for x in R: g.setdefault(x[col] or '(blank)',[]).append(x)
    L=[f'\n### marginal by {col} (confounded; config means)\n','| level | configs | '+' | '.join(m[1] for m in MET)+' |','|---|---|'+'---|'*len(MET)]
    for l,xs in g.items():
        L.append(f'| {l} | {len(xs)} | '+' | '.join(fmt(mean([f(x,k) for x in xs]),k)+f' (n{sum(f(x,k) is not None for x in xs)})' for k,_ in MET)+' |')
    return '\n'.join(L)
open('factor-effects.md','a').write('\n## Marginals\n'+''.join(marg(c) for c in ['topology','leaves','clients_per_leaf','load_U','queue','controller']))

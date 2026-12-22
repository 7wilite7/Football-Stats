import json,glob,sys,collections,statistics as st
sys.path.insert(0,'/home/claude/football-stats/scripts')
from config import LEAGUES
R='/home/claude/football-stats/data'
lo,hi=sys.argv[1],sys.argv[2]
locked=json.load(open(f'{R}/locked_teams.json'))
def norm(s): return s.lower().replace('ü','u').replace('ç','c').replace('ş','s').replace('é','e')
def inscope(L,name,tid):
    m=L['mode']
    if m in('all','table'): return True
    if m=='top5': return str(tid) in locked.get(L['key'],{}).get('teams',{})
    return any(norm(x)[:6] in norm(name) for x in m)
M=collections.defaultdict(list)
for f in glob.glob(f'{R}/matches/*/*.json'):
    d=json.load(open(f))
    if d.get('home',{}).get('score') is None: continue
    M[d['league']].append(d)
for k in M: M[k].sort(key=lambda d:d['utc'])
def ts(d,stat,side):
    v=d['team_stats'].get(stat)
    return None if v is None or v[side] is None else float(v[side])
def teamgames(lg,tid):
    out=[]
    for d in M[lg]:
        for side,key in((0,'home'),(1,'away')):
            if d[key]['id']==tid:
                o=1-side; okey='away' if side==0 else 'home'
                ht=d.get('ht') or [None,None]
                out.append(dict(gf=d[key]['score'],ga=d[okey]['score'],htf=ht[side],hta=ht[o],
                    cf=ts(d,'Corners',side),ca=ts(d,'Corners',o),sotf=ts(d,'Shots on target',side),sota=ts(d,'Shots on target',o),
                    ycf=ts(d,'Yellow cards',side),yca=ts(d,'Yellow cards',o),rcf=ts(d,'Red cards',side) or 0,rca=ts(d,'Red cards',o) or 0,
                    shf=ts(d,'Total shots',side),opp=d[okey]['name'],home=side==0,players=[p for p in d['players'] if p['team']==tid],date=d['date']))
    return out
def rec(gs,fn):
    vals=[fn(g) for g in gs]; vals=[v for v in vals if v is not None]
    if not vals: return None
    l10=vals[-10:]; l5=vals[-5:]
    return (sum(vals),len(vals),sum(l10),len(l10),sum(l5),len(l5))
def ok(r):
    if not r: return None
    s,n,a,b,c,e=r; p=s/n
    if n<6 or e<5: return None
    if p>=0.95: return 'short'
    if p>=0.8 and c>=4: return 'Safer'
    if p>=0.5 and a>=7 and c>=4: return 'Riskier'
    return None
def cards(g,s):
    a=g['ycf' if s=='f' else 'yca']; r=g['rcf' if s=='f' else 'rca']
    return None if a is None else a+r
fixtures=[]
for L in LEAGUES:
    try: fx=json.load(open(f"{R}/fixtures/{L['key']}.json"))
    except Exception: continue
    items=fx if isinstance(fx,list) else fx.get('fixtures',fx.get('matches',[]))
    for m in items:
        u=m.get('utc','')[:16]
        if lo<=u<=hi and (inscope(L,m['home']['name'],m['home']['id']) or inscope(L,m['away']['name'],m['away']['id'])):
            fixtures.append((u,L,m))
fixtures.sort(key=lambda x:x[0])
res=[]
for u,L,m in fixtures:
    lg=L['key']; H,A=m['home'],m['away']
    gH,gA=teamgames(lg,H['id']),teamgames(lg,A['id'])
    picks=[]
    def ladder(label,gs,fn_line,lines,why):
        best=None
        for ln in lines:
            r=rec(gs,lambda g:fn_line(g,ln)); t=ok(r)
            if t in('Safer','Riskier'): best=(label.format(ln=ln),r,t,why)
        if best: picks.append(best)
    for tm,gs,og in((H,gH,gA),(A,gA,gH)):
        nm=tm['name']
        if len(gs)<6: continue
        avg=lambda k,g=gs:(st.mean([x[k] for x in g if x[k] is not None]) if any(x[k] is not None for x in g) else 0)
        oc=avg('ca',og); osa=avg('sota',og)
        ladder(nm+' over {ln}.5 corners',gs,lambda g,l:None if g['cf'] is None else g['cf']>l,[3,4,5,6,7],f"{nm} avg {avg('cf'):.1f}; opponent allows {oc:.1f}")
        ladder(nm+' under {ln}.5 corners',gs,lambda g,l:None if g['cf'] is None else g['cf']<l,[5,4,3],f"{nm} avg {avg('cf'):.1f}")
        ladder(nm+' {ln}+ shots on target',gs,lambda g,l:None if g['sotf'] is None else g['sotf']>=l,[3,4,5,6,7,8],f"{nm} avg {avg('sotf'):.1f}; opponent allows {osa:.1f}")
        cl=[cards(x,'f') for x in gs if cards(x,'f') is not None]
        ladder(nm+' {ln}+ cards',gs,lambda g,l:None if cards(g,'f') is None else cards(g,'f')>=l,[2,3],f"{nm} avg {st.mean(cl) if cl else 0:.1f} cards")
        ladder(nm+' over {ln}.5 goals',gs,lambda g,l:g['gf']>l,[1,2],f"{nm} avg {avg('gf'):.1f} goals")
        ladder(nm+' to score',gs,lambda g,l:g['gf']>0,[0],f"{nm} avg {avg('gf'):.1f} goals; opponent concedes {st.mean([x['ga'] for x in og]) if og else 0:.1f}")
        ladder(nm+' to win either half',gs,lambda g,l:None if g['htf'] is None else (g['htf']>g['hta'] or (g['gf']-g['htf'])>(g['ga']-g['hta'])),[0],"from half-time scores")
        ladder(nm+' to score in both halves',gs,lambda g,l:None if g['htf'] is None else (g['htf']>0 and g['gf']-g['htf']>0),[0],"from half-time scores")
        ladder(nm+' to score 1st half',gs,lambda g,l:None if g['htf'] is None else g['htf']>0,[0],"from half-time scores")
        allp=collections.defaultdict(list)
        for g in gs:
            for p in g['players']:
                if p['start'] and not p['gk'] and p['min']>=45: allp[p['name']].append(p)
        recent=set(p['name'] for g in gs[-3:] for p in g['players'] if p['start'])
        for nm2,ps in allp.items():
            if len(ps)<6 or nm2 not in recent: continue
            def pl_ladder(lbl,key,lines):
                best=None
                for ln in lines:
                    vals=[p[key]>=ln for p in ps]; r=(sum(vals),len(vals),sum(vals[-10:]),len(vals[-10:]),sum(vals[-5:]),len(vals[-5:]))
                    t=ok(r)
                    if t in('Safer','Riskier'): best=(lbl.format(ln=ln),r,t,f"{st.mean([p[key] for p in ps]):.1f} a start")
                if best: picks.append(('P|'+best[0],)+best[1:])
            pl_ladder(nm2+' {ln}+ shots','sh',[2,3,4,5])
            pl_ladder(nm2+' {ln}+ shots on target','sot',[1,2,3])
            pl_ladder(nm2+' to score','g',[1])
            pl_ladder(nm2+' {ln}+ fouls','fc',[2,3])
            pl_ladder(nm2+' {ln}+ tackles','tk',[2,3,4])
    def mm(label,fn):
        rH,rA=rec(gH,fn),rec(gA,fn); tH,tA=ok(rH),ok(rA)
        if tH in('Safer','Riskier') and tA in('Safer','Riskier'):
            picks.append(('M|'+label,rH,rA,'Safer' if tH==tA=='Safer' else 'Riskier',''))
    tc=lambda g:None if g['cf'] is None or g['ca'] is None else g['cf']+g['ca']
    tcd=lambda g:None if cards(g,'f') is None or cards(g,'a') is None else cards(g,'f')+cards(g,'a')
    for ln in(1,2,3): mm(f'Over {ln}.5 goals',lambda g,l=ln:g['gf']+g['ga']>l)
    for ln in(2,3,4): mm(f'Under {ln}.5 goals',lambda g,l=ln:g['gf']+g['ga']<l)
    mm('Both teams to score',lambda g:g['gf']>0 and g['ga']>0)
    mm('Both teams to score - No',lambda g:not(g['gf']>0 and g['ga']>0))
    for ln in(7,8,9,10,11): mm(f'Over {ln}.5 match corners',lambda g,l=ln:None if tc(g) is None else tc(g)>l)
    for ln in(9,10,11,12): mm(f'Under {ln}.5 match corners',lambda g,l=ln:None if tc(g) is None else tc(g)<l)
    for ln in(2,3,4,5): mm(f'Over {ln}.5 match cards',lambda g,l=ln:None if tcd(g) is None else tcd(g)>l)
    mm('Both teams to receive a card',lambda g:None if cards(g,'f') is None else (cards(g,'f')>0 and cards(g,'a')>0))
    res.append(dict(utc=u,league=L['name'],home=H['name'],away=A['name'],nH=len(gH),nA=len(gA),picks=picks))
json.dump(res,open(sys.argv[3],'w'),default=str)
for g in res: print(g['utc'],g['league'],g['home'],'v',g['away'],g['nH'],g['nA'],len(g['picks']))

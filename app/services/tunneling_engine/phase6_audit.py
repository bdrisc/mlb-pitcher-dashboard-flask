"""Independent Python optical geometry and bounded, read-only sensitivity audit."""
import argparse,csv,json,math,random,sqlite3,statistics,time
from collections import defaultdict,Counter
from itertools import combinations,product
from pathlib import Path
from .trajectory import reconstruct,FRONT,BALL_RADIUS
ROOT=Path(__file__).resolve().parent
TIMES=(100,125,150,175,200,225)

def eye(a,b,side='auto'):
    hand=a.get('stand') if side=='auto' and a.get('stand')==b.get('stand') else side
    return ((-2.5 if hand=='R' else 2.5),0.,5.5) if hand in ('L','R') else None

def angle(a,b,e):
    u=[x-y for x,y in zip(a,e)];v=[x-y for x,y in zip(b,e)]
    nu,nv=math.hypot(*u),math.hypot(*v)
    if min(nu,nv)<=BALL_RADIUS:return None
    # Unit-vector chord formula independent of JS atan2(cross,dot).
    return math.degrees(2*math.asin(min(1.,math.hypot(*(x/nu-y/nv for x,y in zip(u,v)))/2)))

def plane(t,y):
    a,b=t.release_t,t.front_t
    if not t.at_reference_time(b)[1]-1e-9<=y<=t.at_reference_time(a)[1]+1e-9:return math.nan
    for _ in range(52):
        m=(a+b)/2
        if t.at_reference_time(m)[1]>y:a=m
        else:b=m
    return (a+b)/2

def end_visible(t):
    g=t.first_ground_contact();return t.front_t if g is None else t.release_t+g

def point(a,b,t,u,e,ends):
    if e is None or not(a.release_t-1e-9<=t<=ends[0]+1e-9 and b.release_t-1e-9<=u<=ends[1]+1e-9):return None
    p,q=a.at_reference_time(t),b.at_reference_time(u);theta=angle(p,q,e)
    if theta is None:return None
    rp,rq=math.dist(p,e),math.dist(q,e)
    return {'angle':theta,'sizeDelta':abs(math.degrees(2*(math.asin(BALL_RADIUS/rp)-math.asin(BALL_RADIUS/rq)))),'xz':12*math.hypot(p[0]-q[0],p[2]-q[2])}

def metrics(a,b,ra,rb,mode,value,side='auto',n=100):
    e=eye(ra,rb,side);ends=(end_visible(a),end_visible(b))
    t,u=(plane(a,FRONT+value),plane(b,FRONT+value)) if mode=='distance' else (a.front_t-value/1000,b.front_t-value/1000)
    d=None if mode=='time' and (ends[0]<a.front_t-1e-9 or ends[1]<b.front_t-1e-9) else point(a,b,t,u,e,ends)
    if d is None:return {'eye':e,'point':None,'profile':None,'eyeRange':None}
    span=min(t-a.release_t,u-b.release_t);profile=None
    if span>1e-8:
        def at(x):return point(a,b,a.release_t+x,b.release_t+x,e,ends)['angle']
        ys=[at(span*i/n) for i in range(n+1)];w=min(.05,span)
        profile={'ms':span*1000,'mean':(sum(ys[1:-1])+(ys[0]+ys[-1])/2)/n,'peak':max(ys),'rate':(ys[-1]-at(span-w))/w,'release':ys[0],'end':ys[-1]}
    angles=[point(a,b,t,u,tuple(x+y for x,y in zip(e,delta)),ends)['angle'] for delta in product((-.5,0,.5),repeat=3)]
    return {'eye':e,'point':d,'profile':profile,'eyeRange':[min(angles),max(angles)]}

def groups(rows):
    d=defaultdict(list)
    for r in rows:d[(r['game_pk'],r['at_bat_number'],r['pitcher'],r['batter'])].append(r)
    return d.values()

def adjacent(rows):
    for g in groups(rows):
        g.sort(key=lambda r:int(r['pitch_number']))
        for a,b in zip(g,g[1:]):
            if int(b['pitch_number'])==int(a['pitch_number'])+1:yield a,b

def quant(values):
    v=sorted(values)
    if not v:return None
    return {'n':len(v),'median':statistics.median(v),'p90':v[round(.9*(len(v)-1))],'p95':v[round(.95*(len(v)-1))]}

def audit(db,sample,games_per_season):
    start=time.monotonic();data={};selected_games={}
    if sample:
        with Path(sample).open(newline='',encoding='utf-8-sig') as f:
            for r in csv.DictReader(f):data.setdefault(int(r['game_year']),[]).append(r)
    else:
        with sqlite3.connect(f'{Path(db).resolve().as_uri()}?mode=ro',uri=True) as c:
            meta=json.loads(c.execute("select value from metadata where key='audit'").fetchone()[0]);assert meta['status']=='PASS' and meta['schema']=='phase5.1'
            for season in (2025,2026):
                print(f'{season}: selecting games from existing index...',flush=True)
                games=[r[0] for r in c.execute('select distinct game from pitches where season=? order by game',(season,))]
                ids=sorted(random.Random(6026+season).sample(games,min(games_per_season,len(games))));selected_games[season]=ids;data[season]=[]
                for i,g in enumerate(ids,1):
                    data[season].extend(json.loads(r[0]) for r in c.execute('select payload from pitches where game=?',(g,)))
                    if i%8==0 or i==len(ids):print(f'{season}: {i}/{len(ids)} games loaded',flush=True)
    report={}
    for year,rows in data.items():
        vals=defaultdict(list);counts=Counter();common=defaultdict(list);rank=[];codes=Counter()
        for i,(ra,rb) in enumerate(adjacent(rows),1):
            counts['adjacent']+=1
            try:a,b=reconstruct(ra),reconstruct(rb)
            except (ValueError,KeyError,TypeError,OverflowError):counts['invalid_tracking']+=1;continue
            e=eye(ra,rb);ends=(end_visible(a),end_visible(b))
            if e is None:counts['unknown_or_mixed_hand']+=1;continue
            if ends[0]<a.front_t-1e-9 or ends[1]<b.front_t-1e-9:counts['ground_arrival_excluded']+=1
            d={str(ms):None if ends[0]<a.front_t-1e-9 or ends[1]<b.front_t-1e-9 else point(a,b,a.front_t-ms/1000,b.front_t-ms/1000,e,ends) for ms in TIMES}
            d['23.8ft']=point(a,b,plane(a,FRONT+23.8),plane(b,FRONT+23.8),e,ends)
            for k,v in d.items():
                if v:vals[k].append(v['angle']);counts[k+'_valid']+=1
            if all(d.values()):
                for k,v in d.items():common[k].append(v['angle'])
                codes[(ra.get('pitch_type',''),rb.get('pitch_type',''))]+=1
            if d['150']:
                m=metrics(a,b,ra,rb,'time',150,n=100);fine=metrics(a,b,ra,rb,'time',150,n=400)
                if m['profile'] and fine['profile']:
                    vals['early_mean_150'].append(m['profile']['mean']);vals['early_peak_150'].append(m['profile']['peak']);vals['mean_grid_error'].append(abs(m['profile']['mean']-fine['profile']['mean']));vals['peak_grid_error'].append(abs(m['profile']['peak']-fine['profile']['peak']));vals['eye_range_width_150'].append(m['eyeRange'][1]-m['eyeRange'][0]);vals['rate_150'].append(m['profile']['rate'])
            if i%2000==0:print(f'{year}: {i:,} adjacent pairs evaluated',flush=True)
        # Matched cohort rank stability against 150 ms. Average ranks for ties.
        def ranks(xs):
            order=sorted(range(len(xs)),key=xs.__getitem__);out=[0.]*len(xs);i=0
            while i<len(xs):
                j=i+1
                while j<len(xs) and xs[order[j]]==xs[order[i]]:j+=1
                for k in order[i:j]:out[k]=(i+j-1)/2
                i=j
            return out
        def rho(a,b):
            if len(a)<2:return None
            try:return statistics.correlation(ranks(a),ranks(b))
            except statistics.StatisticsError:return None
        baseline=common['150'];report[year]={'rows':len(rows),'counts':dict(counts),'angle_deg_by_definition':{k:quant(vals[k]) for k in [*map(str,TIMES),'23.8ft']},'common_cohort_n':len(baseline),'matched_rank_correlation_vs_150ms':{k:rho(v,baseline) for k,v in common.items()},'profile_and_sensitivity':{k:quant(vals[k]) for k in ['early_mean_150','early_peak_150','mean_grid_error','peak_grid_error','eye_range_width_150','rate_150']},'common_pitch_pair_types':{f'{k[0]}->{k[1]}':v for k,v in codes.most_common(10)}}
    return {'status':'PASS' if all(r['counts'].get('adjacent',0)>0 and r['common_cohort_n']>0 for r in report.values()) else 'INSUFFICIENT_DATA','scope':'189-pitch fixture' if sample else 'deterministic random game sample; descriptive only, not full league','games_per_season_requested':games_per_season,'selected_games':selected_games,'definitions':'degrees, common fixed assumed eye; 100/125/150/175/200/225 ms remaining and 23.8 ft; release-aligned early window; no extrapolation','seasons':report,'elapsed_seconds':round(time.monotonic()-start,2)}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--db',type=Path,default=ROOT/'data/pitches.sqlite');p.add_argument('--sample',type=Path);p.add_argument('--games-per-season',type=int,default=8);p.add_argument('--out',type=Path,default=ROOT/'phase6_sensitivity_audit.json');args=p.parse_args();assert 1<=args.games_per_season<=100
    result=audit(args.db,args.sample,args.games_per_season);args.out.write_text(json.dumps(result,indent=2,allow_nan=False),encoding='utf-8');print(f"{result['status']} — {args.out}",flush=True)

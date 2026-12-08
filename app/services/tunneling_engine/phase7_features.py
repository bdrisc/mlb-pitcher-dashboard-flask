"""Cached, game-batched Phase 7 features; source SQLite is strictly read-only."""
import argparse, hashlib, json, math, os, random, sqlite3, time
from collections import Counter
from contextlib import closing
from pathlib import Path
import numpy as np
import pandas as pd
from .trajectory import reconstruct, time_at_y, FRONT, BALL_RADIUS
from .phase6_audit import end_visible
ROOT=Path(__file__).resolve().parent
VERSION='7.1'
TIMES=(100,125,150,175,200,225)
SWINGS={'swinging_strike','swinging_strike_blocked','foul','foul_tip','hit_into_play','hit_into_play_no_out','hit_into_play_score','foul_bunt','missed_bunt','bunt_foul_tip'}
WHIFFS={'swinging_strike','swinging_strike_blocked'}
BUNTS={'foul_bunt','missed_bunt','bunt_foul_tip'}
TAKES={'ball','blocked_ball','called_strike','hit_by_pitch','pitchout','intent_ball','automatic_ball','automatic_strike'}
INPLAY={'hit_into_play','hit_into_play_no_out','hit_into_play_score'}
ACTUAL_EXCLUDE={'automatic_ball','automatic_strike','intent_ball','pitchout'}
NUM=('release_speed','pfx_x','pfx_z','release_pos_x','release_pos_y','release_pos_z','release_extension','release_spin_rate','balls','strikes','sz_top','sz_bot')

def atomic_json(path,obj):
    tmp=path.with_suffix(path.suffix+'.tmp');tmp.write_text(json.dumps(obj,indent=2,allow_nan=False),encoding='utf-8');os.replace(tmp,path)

def num(v):
    try:
        x=float(v);return x if math.isfinite(x) else np.nan
    except (ValueError,TypeError):return np.nan

def actual(r):return bool(r.get('pitch_type')) and r['pitch_type']!='UN' and r.get('description') not in ACTUAL_EXCLUDE

def arr(t):return [t.x50,50,t.z50,t.vx,t.vy,t.vz,t.ax,t.ay,t.az,t.release_t,t.front_t,end_visible(t),time_at_y(t.vy,t.ay,FRONT+23.8)]

def pos(a,t):
    if t.ndim==1:return a[:,:3]+a[:,3:6]*t[:,None]+.5*a[:,6:9]*t[:,None]**2
    return a[:,None,:3]+a[:,None,3:6]*t[:,:,None]+.5*a[:,None,6:9]*t[:,:,None]**2

def ang(p,q,e):
    if p.ndim==3:e=e[:,None,:]
    u=p-e;v=q-e;ru=np.linalg.norm(u,axis=-1);rv=np.linalg.norm(v,axis=-1)
    with np.errstate(invalid='ignore',divide='ignore'):
        z=np.degrees(2*np.arcsin(np.minimum(1,np.linalg.norm(u/ru[...,None]-v/rv[...,None],axis=-1)/2)))
    return np.where((ru>BALL_RADIUS)&(rv>BALL_RADIUS),z,np.nan)

def optical(a,b,h):
    a=np.asarray(a,dtype=float);b=np.asarray(b,dtype=float);h=np.asarray(h)
    e=np.column_stack([np.where(h=='R',-2.5,2.5),np.zeros(len(h)),np.full(len(h),5.5)])
    e[~np.isin(h,['R','L'])]=np.nan
    out={};ground=(a[:,11]<a[:,10]-1e-9)|(b[:,11]<b[:,10]-1e-9)
    valid=np.isfinite(a).all(1)&np.isfinite(b).all(1)
    out['tracked']=valid.astype(int);out['ground']=np.where(valid,ground.astype(float),np.nan);out['ground_prev']=np.where(valid,(a[:,11]<a[:,10]-1e-9).astype(float),np.nan);out['ground_cur']=np.where(valid,(b[:,11]<b[:,10]-1e-9).astype(float),np.nan)
    out['unusual']=np.where(valid,((a[:,10]-a[:,9]<.25)|(a[:,10]-a[:,9]>.7)|(b[:,10]-b[:,9]<.25)|(b[:,10]-b[:,9]>.7)).astype(float),np.nan)
    def point(t,u,arrival=False):
        ok=valid&(t>=a[:,9]-1e-9)&(t<=a[:,11]+1e-9)&(u>=b[:,9]-1e-9)&(u<=b[:,11]+1e-9)
        if arrival:ok&=~ground
        p,q=pos(a,t),pos(b,u);p[~ok]=np.nan;q[~ok]=np.nan
        return p,q,ok
    p,q,_=point(a[:,10],b[:,10],True);out['plate_sep']=12*np.linalg.norm((p-q)[:,[0,2]],axis=1)
    for prefix,x in [('prev',p),('cur',q)]:
        out[prefix+'_x']=x[:,0];out[prefix+'_z']=x[:,2]
    out['flight_delta']=np.where(valid&~ground,1000*np.abs((a[:,10]-a[:,9])-(b[:,10]-b[:,9])),np.nan)
    for label,t,u,arrival in [('distance',a[:,12],b[:,12],False)]+[(str(ms),a[:,10]-ms/1000,b[:,10]-ms/1000,True) for ms in TIMES]:
        p,q,ok=point(t,u,arrival);out['angle_'+label]=ang(p,q,e);out['xz_'+label]=12*np.linalg.norm((p-q)[:,[0,2]],axis=1)
        if label not in ('150','distance'):continue
        span=np.minimum(t-a[:,9],u-b[:,9]);span=np.where(ok&(span>1e-8),span,np.nan)
        grid=span[:,None]*np.linspace(0,1,101);profile=ang(pos(a,a[:,9,None]+grid),pos(b,b[:,9,None]+grid),e)
        out['mean_'+label]=(profile[:,1:-1].sum(1)+(profile[:,0]+profile[:,-1])/2)/100
        # Maximum propagates unavailable values instead of silently skipping them.
        out['peak_'+label]=np.max(profile,axis=1);out['release_angle_'+label]=profile[:,0]
        w=np.minimum(.05,span);out['rate_'+label]=(profile[:,-1]-ang(pos(a,a[:,9]+span-w),pos(b,b[:,9]+span-w),e))/w
        out['window_'+label]=1000*span
        with np.errstate(invalid='ignore',divide='ignore'):
            out['size_'+label]=np.degrees(2*np.abs(np.arcsin(BALL_RADIUS/np.linalg.norm(p-e,axis=1))-np.arcsin(BALL_RADIUS/np.linalg.norm(q-e,axis=1))))
        # sensitivity only at reference 150ms; bounded 27 positions.
        if label=='150':
            from itertools import product
            vals=np.stack([ang(p,q,e+np.array(d)) for d in product((-.5,0,.5),repeat=3)])
            out['eye_range_150']=np.max(vals,axis=0)-np.min(vals,axis=0)
    out['gain']=out['plate_sep']-out['xz_distance'];return out

def pack_pairs(rows):
    counts=Counter();records=[];aa=[];bb=[];hands=[];last=None;last_t=None
    for r in rows:
        counts['pitches']+=1
        t=None
        if actual(r):
            try:t=arr(reconstruct(r))
            except (ValueError,KeyError,TypeError,OverflowError,ZeroDivisionError):pass
        if last is not None and all(r[k]==last[k] for k in ('game_pk','at_bat_number','pitcher','batter')) and int(r['pitch_number'])==int(last['pitch_number'])+1:
            counts['adjacent_slots']+=1
            if actual(r) and actual(last) and r.get('pitcher') and r.get('batter'):
                counts['actual_pairs']+=1
                d={'season':int(r['game_year']),'game':int(r['game_pk']),'pa':int(r['at_bat_number']),'pn':int(r['pitch_number']),'pitcher':int(r['pitcher']),'batter':int(r['batter']),'name':r.get('player_name',''),'date':r.get('game_date',''),'type':r['pitch_type'],'prev_type':last['pitch_type'],'hand':r.get('stand',''),'throws':r.get('p_throws',''),'description':r.get('description',''),'events':r.get('events',''),'prev_description':last.get('description','')}
                for pre,row in [('cur',r),('prev',last)]:
                    for k in NUM:d[pre+'_'+k]=num(row.get(k))
                d['release_sep']=12*math.sqrt(sum((d['cur_'+k]-d['prev_'+k])**2 for k in ('release_pos_x','release_pos_y','release_pos_z')))
                records.append(d);aa.append(last_t or [np.nan]*13);bb.append(t or [np.nan]*13);hands.append(r.get('stand') if r.get('stand')==last.get('stand') else '')
            else:counts['nonactual_or_missing_id_pairs']+=1
        last,last_t=r,t
    if not records:return pd.DataFrame(),counts
    out=pd.DataFrame(records);blocks=[]
    for i in range(0,len(records),2048):blocks.append(pd.DataFrame(optical(aa[i:i+2048],bb[i:i+2048],hands[i:i+2048])))
    return pd.concat([out,pd.concat(blocks,ignore_index=True)],axis=1),counts

def build(db,cache,limit=0):
    cache.mkdir(parents=True,exist_ok=True);start=time.monotonic();db=Path(db).resolve();stat=db.stat()
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as c:
        raw=c.execute("select value from metadata where key='audit'").fetchone()[0];audit=json.loads(raw)
        if audit['status']!='PASS' or audit['schema']!='phase5.1' or audit.get('baseline_override'):raise ValueError('Validated phase5.1 index required')
        if audit['mode']!='full' and limit==0:raise ValueError('Full research requires full index; use pilot for fixture')
        provenance={'version':VERSION,'feature_code_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'source_audit_sha256':hashlib.sha256(raw.encode()).hexdigest(),'source_bytes':stat.st_size,'source_mtime_ns':stat.st_mtime_ns,'limit':limit,'source_mode':audit['mode']}
        mp=cache/'manifest.json'
        if mp.exists():
            m=json.loads(mp.read_text());
            if m['provenance']!=provenance:raise ValueError('Research cache provenance changed; choose a new cache directory (no pitch index rebuild)')
        else:m={'provenance':provenance,'chunks':{},'complete':False};atomic_json(mp,m)
        total=Counter();total_pitches=Counter();selected={}
        for year in (2025,2026):
            games=[r[0] for r in c.execute('SELECT DISTINCT game FROM pitches WHERE season=? ORDER BY game',(year,))]
            if limit:games=sorted(random.Random(707+year).sample(games,min(limit,len(games))))
            selected[str(year)]=games
            for i in range(0,len(games),32):
                batch=games[i:i+32];key=f'{year}-{i//32:03d}';path=cache/(key+'.csv.gz')
                old=m['chunks'].get(key)
                if old and path.exists() and old['games']==batch and old['sha256']==hashlib.sha256(path.read_bytes()).hexdigest():counts=Counter(old['counts'])
                else:
                    rows=[json.loads(r[0]) for g in batch for r in c.execute('SELECT payload FROM pitches WHERE game=? ORDER BY pa,pn',(g,))]
                    df,counts=pack_pairs(rows);tmp=path.with_suffix('.tmp');df.to_csv(tmp,index=False,compression={'method':'gzip','compresslevel':2},float_format='%.10g');os.replace(tmp,path)
                    m['chunks'][key]={'games':batch,'counts':dict(counts),'rows':len(df),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()};atomic_json(mp,m)
                total.update(counts);total_pitches[year]+=counts['pitches'];print(f'{year}: {min(i+32,len(games))}/{len(games)} games cached; {total["actual_pairs"]:,} total pairs',flush=True)
        if not limit:
            for r in audit['seasons']:
                if total_pitches[r['season']]!=r['rows']:raise ValueError('Full scan count mismatch')
        now=db.stat()
        if (stat.st_size,stat.st_mtime_ns)!=(now.st_size,now.st_mtime_ns):raise ValueError('Source index changed during research')
        m.update(complete=True,counts=dict(total),season_pitches=dict(total_pitches),selected_games=selected,elapsed_seconds=round(time.monotonic()-start,2));atomic_json(mp,m);return m

def load(cache):
    m=json.loads((cache/'manifest.json').read_text());assert m['complete']
    chunks=[]
    for key,v in sorted(m['chunks'].items()):
        p=cache/(key+'.csv.gz');assert hashlib.sha256(p.read_bytes()).hexdigest()==v['sha256'],key
        if v['rows']:
            fields=pd.read_csv(p,nrows=0).columns;strings={'name','date','type','prev_type','hand','throws','description','events','prev_description'};ints={'season','game','pa','pn','pitcher','batter','tracked'};dtypes={k:('int64' if k in ints else 'float32') for k in fields if k not in strings};chunks.append(pd.read_csv(p,low_memory=False,dtype=dtypes))
    df=pd.concat(chunks,ignore_index=True);assert len(df)==m['counts']['actual_pairs'] and not df.duplicated(['game','pa','pn']).any();return df,m

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--db',type=Path,default=ROOT/'data/pitches.sqlite');p.add_argument('--cache',type=Path,required=True);p.add_argument('--games-per-season',type=int,default=0);a=p.parse_args();build(a.db,a.cache,a.games_per_season)

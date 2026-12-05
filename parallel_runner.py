"""V0367 shadow forecasts. Never authorizes a production or betting-ready run."""
from __future__ import annotations
import argparse, hashlib, json, shutil, re
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse
import numpy as np
import pandas as pd
import carry_engine as base
import pipeline as gate
import roster_quality as qa
from injury_engine import scenario_draw,participation_probability

VERSION='BIJAN_V0367_SHADOW'
MODELS={'A_ORIGINAL':None,'B_PARTICIPATION':'PARTICIPATION','C_COMBINED_75':'COMBINED_75'}
KEY=['game_id','team','player_id']
CTX=KEY+['report_status','practice_status','return_eligible','prior_appearance_carries','missed_team_games','prior_appearance_count','prior_injury_out','pre_absence_lead','same_team_history','source_file','source_sha256','source_url','published_utc','captured_utc','reviewed_by']
DRAWS=20000
ROOT=Path(__file__).resolve().parent

def now(): return pd.Timestamp.now(tz='UTC')
def ts(s):
    t=pd.Timestamp(s)
    if pd.isna(t) or t.tzinfo is None: raise ValueError('Timezone-aware timestamp required')
    return t.tz_convert('UTC')
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p): return pd.read_csv(p,dtype=str,keep_default_na=False)
def write_json(p,d): Path(p).write_text(json.dumps(d,indent=2,default=str))
def ensure_fresh(out,inputs):
    out=Path(out).resolve()
    for p in inputs:
        if p is None:continue
        p=Path(p).resolve()
        if p==out or p in out.parents or out in p.parents:raise ValueError('Output must be separate from all input paths')
    out.mkdir(parents=True,exist_ok=False)
    return out

def pool_from_capture(capture,out,review,stage,clock):
    # Both paths run the existing gate. The early path is a separate unverified research experiment.
    games,pool,excluded=gate.prepare(capture,out/'GATE',review if stage=='reviewed' else None,clock)
    if stage=='reviewed':return games,pool,excluded
    if review is not None:raise ValueError('Use reviewed stage with review evidence')
    capture=Path(capture); manifest=json.loads((capture/'capture_manifest.json').read_text()); cap=ts(manifest['created_utc'])
    if manifest['mode']!='live' or not cap<=clock or clock-cap>pd.Timedelta(minutes=90):raise ValueError('Early capture must be live, fresh and pregame')
    c=read(out/'GATE/qa/candidate_pool_by_game.csv');s=read(capture/'game_schedule.csv')
    ready=[];pools=[];ex=[];blocked=[]
    for g in s.itertuples(index=False):
        k=ts(g.kickoff)
        if not clock<k<=clock+pd.Timedelta(hours=3):continue
        x=c[c.game_id.eq(g.id)].copy();cur=x[x.research_current_candidate.str.lower().eq('true')].copy()
        if x.identity_conflict.str.lower().eq('true').any() or cur.player_id.duplicated().any():blocked.append((g.id,'identity conflict'));continue
        # Explicit provider inactive is a conservative exclusion, still subject to ID review.
        inactive=cur[cur.availability.eq('CONFIRMED_PROVIDER_INACTIVE')].copy();cur=cur[~cur.player_id.isin(inactive.player_id)].copy()
        if any(not cur[(cur.team==t)&cur.position.eq('RB')].shape[0] for t in (g.home,g.away)):blocked.append((g.id,'missing RB pool'));continue
        cur['depth_rank']=pd.to_numeric(cur.safe_depth_rank,errors='coerce');cur['is_53man_candidate']=True;cur['role']='';cur['availability']='PROVISIONAL_NOT_VERIFIED'
        ready.append(dict(game_id=g.id,home=g.home,away=g.away,kickoff_utc=g.kickoff));pools.append(cur);ex.append(inactive)
    pd.DataFrame(blocked,columns=['game_id','reason']).to_csv(out/'EARLY_BLOCKED.csv',index=False)
    return pd.DataFrame(ready,columns=['game_id','home','away','kickoff_utc']),pd.concat(pools,ignore_index=True) if pools else pd.DataFrame(columns=KEY),pd.concat(ex,ignore_index=True) if ex else pd.DataFrame(columns=KEY)

def context_features(pf,games,ctx,fit,out,clock):
    pf=pf.copy();pf['participation_probability']=1.;pf['report_status']='UNKNOWN_NO_REVIEWED_REPORT';pf['practice_status']='Unknown';pf['return_eligible']=False;pf['prior_appearance_carries']=0.;pf['missed_team_games']=0;pf['context_status']='NO_REVIEWED_CONTEXT';pf['participation_override']='NONE'
    template=pf.loc[pf.position.eq('RB'),KEY].copy().reindex(columns=CTX);template.to_csv(out/'INJURY_CONTEXT_TEMPLATE.csv',index=False)
    if ctx is None:return pf
    ctx=Path(ctx).resolve();r=read(ctx/'INJURY_CONTEXT.csv');
    if not set(CTX)<=set(r):raise ValueError('Missing context columns')
    # Blank template rows are allowed; partially completed claims are not.
    r=r[r[[c for c in CTX if c not in KEY]].ne('').any(axis=1)].copy()
    if r.duplicated(KEY).any():raise ValueError('Duplicate context identity')
    lookup={tuple(row):i for i,row in zip(pf.index,pf[KEY].itertuples(index=False,name=None))};kick=games.set_index('game_id').kickoff_utc.to_dict()
    archive=out/'INJURY_CONTEXT';archive.mkdir();r.to_csv(archive/'INJURY_CONTEXT.csv',index=False)
    for row in r.itertuples(index=False):
        key=(row.game_id,row.team,row.player_id)
        if key not in lookup or pf.at[lookup[key],'position']!='RB':raise ValueError('Context player missing from shared RB pool: '+str(key))
        i=lookup[key];k=ts(kick[row.game_id]);pub=ts(row.published_utc);cap=ts(row.captured_utc)
        if not k-pd.Timedelta(days=10)<=pub<=cap<=clock<k:raise ValueError('Context not timestamp-screened pregame')
        u=urlparse(row.source_url)
        if u.scheme!='https' or not u.hostname or not row.reviewed_by.strip():raise ValueError('Context requires HTTPS source and human reviewer')
        p=(ctx/row.source_file).resolve()
        if ctx not in p.parents or not p.is_file() or not p.stat().st_size or sha(p)!=row.source_sha256:raise ValueError('Invalid context source capture')
        (archive/row.source_sha256).write_bytes(p.read_bytes())
        if row.report_status not in {'','No designation','Questionable','Doubtful','Out'}:raise ValueError('Unsupported injury designation')
        if row.return_eligible not in {'','YES','NO'}:raise ValueError('Use YES/NO for return_eligible')
        # These are reviewer-attested historical inputs, not automatic verification.
        if row.return_eligible=='YES':
            gap=int(row.missed_team_games);prior=float(row.prior_appearance_carries)
            if not 1<=gap<=10 or not np.isfinite(prior) or not 10<=prior<=70 or int(row.prior_appearance_count)<3 or any(x!='YES' for x in (row.prior_injury_out,row.pre_absence_lead,row.same_team_history)):raise ValueError('Invalid qualifying return history')
            pf.loc[i,['return_eligible','prior_appearance_carries','missed_team_games']]=[True,prior,gap]
        if row.report_status:
            if row.report_status=='Out' and pf.at[i,'availability']=='HUMAN_REVIEWED_ACTIVE':raise ValueError('Out report conflicts with reviewed active roster; resolve evidence')
            if pf.at[i,'availability']=='HUMAN_REVIEWED_ACTIVE':
                pf.at[i,'participation_probability']=1.;pf.at[i,'participation_override']='REVIEWED_ELIGIBILITY_NO_CONDITIONAL_PLAY_FIT'
            else:pf.at[i,'participation_probability']=participation_probability(row.report_status,row.practice_status or 'Unknown',fit)
            pf.at[i,'report_status']=row.report_status;pf.at[i,'practice_status']=row.practice_status or 'Unknown'
        pf.at[i,'context_status']='HUMAN_REVIEWED_RESEARCH_INPUT'
    return pf

def fit_from_file(path):
    f=json.loads(Path(path).read_text())
    if f.get('seasons')!=[2021,2022,2023]:raise ValueError('Unexpected participation fit training seasons')
    return {'global':f['global'],'status':f['status'],'practice':{(r['status'],r['practice']):r['p'] for r in f['practice']}}

def simulate(teams,players,stats,fit,excluded,draws=DRAWS):
    if draws!=DRAWS:raise ValueError('Frozen protocol uses exactly 20,000 draws')
    pred=[];checks=[];raw={};mapping=[];ex=set(excluded[KEY].itertuples(index=False,name=None))
    for gid,gt in teams.groupby('game_id',sort=True):
        if len(gt)!=2 or gt.team.nunique()!=2:raise ValueError('Two distinct sides required')
        seed=int(hashlib.sha256((VERSION+gid).encode()).hexdigest()[:8],16);rng=np.random.default_rng(seed);latent=rng.standard_normal(draws)
        for t in gt.sort_values('team').itertuples(index=False):
            pf=players[(players.game_id==gid)&(players.team==t.team)].copy().sort_values(['position','player_id']);
            if pf.player_id.duplicated().any() or any((gid,t.team,pid) in ex for pid in pf.player_id):raise ValueError('Duplicate or excluded player in forecast pool')
            vol=np.clip(np.rint(t.team_rush_mean_input+2.2*latent+6*rng.standard_normal(draws)),0,70).astype(np.int16);_,tw,ws=base.team_recent(stats,t.team);w=np.linspace(.7,1.3,len(ws));w/=w.sum();weighted=float(tw.set_index('week').reindex(ws).carries.to_numpy()@w);tr=SimpleNamespace(**t._asdict(),weighted_team_carries=weighted)
            # Original allocation code, not the vectorized approximation, is the benchmark.
            sr=int(hashlib.sha256((gid+'|'+t.team).encode()).hexdigest()[:8],16)
            an,ac=base.draw_one_team(np.random.default_rng(sr),t,pf,fit,vol,draws,'TWO_STAGE_ROLE_V0351');rb=pf.position.eq('RB');participation_effect=bool((pf.loc[rb,'participation_probability']<1).any());return_effect=bool(pf.loc[rb,'return_eligible'].any());bn,bc=an,ac
            if participation_effect:bn,bc=scenario_draw(np.random.default_rng(sr),tr,pf,fit,vol,'PARTICIPATION')
            cn,cc=bn,bc
            if return_effect:cn,cc=scenario_draw(np.random.default_rng(sr),tr,pf,fit,vol,'COMBINED_75')
            for model,(names,counts) in zip(MODELS,[(an,ac),(bn,bc),(cn,cc)]):
                if names!=an or counts.shape!=(draws,len(names)) or not np.array_equal(counts.sum(1),vol):raise ValueError('Shared pool/volume conservation violation')
                key=f'{gid}__{t.team}__{model}';raw[key]=counts;mapping.extend(dict(array_key=key,column=j,game_id=gid,team=t.team,model=model,player_id=pid) for j,pid in enumerate(names));checks.append(dict(game_id=gid,team=t.team,model=model,draws=draws,team_carry_mean=float(vol.mean()),conservation_failures=0,volume_sha256=hashlib.sha256(vol.tobytes()).hexdigest(),participation_effect=participation_effect,return_effect=return_effect,bet_ready=False))
                for j,pid in enumerate(names):
                    z=counts[:,j];p=pf[pf.player_id==pid];info=p.iloc[0] if not p.empty else None
                    if model!='A_ORIGINAL' and info is not None and info.position=='RB' and info.participation_probability==0 and np.any(z):raise ValueError('Unavailable RB received carries')
                    pred.append(dict(game_id=gid,team=t.team,model=model,player_id=pid,player_name=info.player_name if info is not None else 'Anonymous residual',position=info.position if info is not None else 'OTHER',mean=float(z.mean()),p10=float(np.quantile(z,.1)),p50=float(np.quantile(z,.5)),p90=float(np.quantile(z,.9)),p10plus=float(np.mean(z>=10)),p15plus=float(np.mean(z>=15)),p20plus=float(np.mean(z>=20)),p_positive=float(np.mean(z>0)),participation_probability=info.participation_probability if info is not None else np.nan,return_eligible=bool(info.return_eligible) if info is not None else False,report_status=info.report_status if info is not None else '',bet_ready=False))
    return pd.DataFrame(pred),pd.DataFrame(checks),raw,pd.DataFrame(mapping)

def run(capture,output,stage,review=None,context=None,stats_csv=None,template_only=False):
    if stage=='reviewed' and review is None:raise ValueError('Reviewed stage requires existing complete player and team review files')
    out=ensure_fresh(output,[capture,review,context,stats_csv]);start=now();games,pool,ex=pool_from_capture(capture,out,review,stage,start)
    if games.empty:
        write_json(out/'STATUS.json',{'status':'BLOCKED_NO_MATCHUPS','bet_ready':False,'stage':stage});return False
    if template_only:
        pool.loc[pool.position.eq('RB'),KEY].reindex(columns=CTX).to_csv(out/'INJURY_CONTEXT_TEMPLATE.csv',index=False)
        write_json(out/'STATUS.json',{'status':'TEMPLATE_ONLY_NO_FORECAST','stage':stage,'bet_ready':False});return False
    ids=games.game_id.str.extract(r'^(\d{4})_(\d{2})_');
    if ids.isna().any().any() or len(ids.drop_duplicates())!=1:raise ValueError('Select one season/week')
    season,week=map(int,ids.iloc[0]);
    if season<=2025:raise ValueError('Live fit includes seasons through 2025; not a historical replay')
    # Carry engine normalizes LA to LAR; use the same convention for all shared inputs.
    if stats_csv:
        raw=pd.read_csv(stats_csv,dtype={'player_id':str});stats_origin='USER_SUPPLIED_PRIOR_WEEK_STATS_NOT_INDEPENDENTLY_AUTHENTICATED'
    else:
        import nflreadpy as nfl
        raw=nfl.load_player_stats(season,summary_level='week').to_pandas();stats_origin='NFLVERSE_LIVE_DOWNLOAD'
    stats=base.prep_stats(raw,season,week)
    if stats.week.max()<week-1:raise ValueError('Stale weekly stats')
    norm={'LA':'LAR','JAC':'JAX','WSH':'WAS'}
    # Keep original game/team keys for review matching; adapt stats to collector naming.
    for team in set(games.home)|set(games.away):
        a=norm.get(team,team)
        if a!=team:
            stats['team']=stats.team.replace({a:team});stats['opponent_team']=stats.opponent_team.replace({a:team})
    teams,players,flags=base.build_features(stats,games,pool);history=ROOT/'data/HISTORY_2022_2025.csv';fitfile=ROOT/'data/participation_fit.json';fit=base.fit_v0351_historical(pd.read_csv(history));avfit=fit_from_file(fitfile);players=context_features(players,games,context,avfit,out,start)
    pred,checks,raw,mapping=simulate(teams,players,stats,fit,ex)
    for name,d in [('GAMES',games),('SHARED_POOL',pool),('EXCLUDED',ex),('TEAM_FEATURES',teams),('PLAYER_FEATURES',players),('WARNINGS',flags),('PLAYER_FORECASTS',pred),('DRAW_CHECKS',checks),('DRAW_INDEX',mapping),('PREGAME_STATS_USED',stats)]:d.to_csv(out/(name+'.csv'),index=False)
    np.savez_compressed(out/'RAW_CARRY_DRAWS.npz',**raw)
    shutil.copytree(capture,out/'COLLECTOR_CAPTURE')
    if review:shutil.copytree(review,out/'REVIEW_EVIDENCE')
    shutil.copy2(fitfile,out/'PARTICIPATION_FIT.json');shutil.copy2(history,out/'CARRY_TRAINING.csv')
    code_names=['parallel_runner.py','injury_engine.py','carry_engine.py','pipeline.py','roster_quality.py','roster_runner.py']
    (out/'CODE_SNAPSHOT').mkdir()
    for n in code_names:shutil.copy2(ROOT/n,out/'CODE_SNAPSHOT'/n)
    frozen=now()
    if frozen>=min(map(ts,games.kickoff_utc)):raise ValueError('Crossed kickoff: no valid freeze manifest')
    files={str(p.relative_to(out)):sha(p) for p in out.rglob('*') if p.is_file()};code={n:sha(ROOT/n) for n in ['parallel_runner.py','injury_engine.py','carry_engine.py','pipeline.py','roster_quality.py','roster_runner.py']}
    write_json(out/'IMMUTABLE_MANIFEST.json',dict(version=VERSION,stage=stage,classification='UNVERIFIED_EARLY_SHADOW_RESEARCH' if stage=='early' else 'HUMAN_REVIEWED_SHADOW_RESEARCH',bet_ready=False,frozen_utc=str(frozen),started_utc=str(start),games=games.game_id.tolist(),models=list(MODELS),draws=DRAWS,stats_origin=stats_origin,context_rows=int(players.context_status.ne('NO_REVIEWED_CONTEXT').sum()),code_sha256=code,files=files,limitations=['Hash manifest detects modification only against externally preserved original; not storage immutability','No automated context source authentication or historical return extraction','No injury context defaults to provisional retention; no evidence of active status','Final reviewed roster gate remains mandatory for reviewed stage','Participation fit means snaps/appearance, not official roster eligibility; disabled for human-reviewed active players because conditional-on-active calibration is unavailable','Return inputs manually attested; live integration unvalidated','No rushing yards or full game simulation']))
    return True

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--capture',required=True);p.add_argument('--output',required=True);p.add_argument('--stage',choices=['early','reviewed'],required=True);p.add_argument('--review');p.add_argument('--context');p.add_argument('--stats-csv');p.add_argument('--template-only',action='store_true');a=p.parse_args();ok=run(a.capture,a.output,a.stage,a.review,a.context,a.stats_csv,a.template_only);print('FROZEN_RESEARCH' if ok else 'NO_FREEZE: see STATUS.json')

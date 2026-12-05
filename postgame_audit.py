"""Score preserved V0367 forecasts, never rerun or modify them."""
import argparse,json,math,shutil
from pathlib import Path
import numpy as np,pandas as pd
from parallel_runner import KEY,MODELS,ts,sha,now,ensure_fresh,write_json
ACT=KEY+['carries','source_url','captured_utc','result_status']
ODDS=KEY+['book','market','line','side','american_odds','quote_utc','source_url','quote_type']

def verify(root):
    root=Path(root).resolve();m=json.loads((root/'IMMUTABLE_MANIFEST.json').read_text());
    if m.get('version')!='BIJAN_V0367_SHADOW' or m.get('bet_ready') is not False:raise ValueError('Not a V0367 research freeze')
    files=m['files'];actual={str(p.relative_to(root)) for p in root.rglob('*') if p.is_file()}-{'IMMUTABLE_MANIFEST.json'}
    if actual!=set(files):raise ValueError('Archive file list changed')
    for f,d in files.items():
        p=(root/f).resolve()
        if root not in p.parents or sha(p)!=d:raise ValueError('Freeze file hash mismatch: '+f)
    g=pd.read_csv(root/'GAMES.csv');fr=ts(m['frozen_utc'])
    if fr>=min(map(ts,g.kickoff_utc)):raise ValueError('Freeze was not pregame')
    return m,g

def price_profit(a):
    if not math.isfinite(a) or abs(a)<100:raise ValueError('Invalid American odds')
    return a/100 if a>0 else 100/abs(a)

def audit(freeze,actual,output,odds=None):
    root=Path(freeze).resolve();m,g=verify(root);out=ensure_fresh(output,[root,actual,odds]);fr=ts(m['frozen_utc']);clock=now();kicks={r.game_id:ts(r.kickoff_utc) for r in g.itertuples()};teams={(r.game_id,t) for r in g.itertuples() for t in (r.home,r.away)}
    a=pd.read_csv(actual,dtype={'player_id':str},keep_default_na=False)
    if not set(ACT)<=set(a) or a.duplicated(KEY).any():raise ValueError('Actuals missing columns or duplicate identity')
    a['carries']=pd.to_numeric(a.carries,errors='raise');
    if not np.isfinite(a.carries).all() or (a.carries<0).any() or (a.carries%1!=0).any():raise ValueError('Invalid actual carries')
    for r in a.itertuples():
        if r.result_status!='FINAL' or (r.game_id,r.team) not in teams or not r.source_url.startswith('https://') or not kicks[r.game_id]<ts(r.captured_utc)<=clock:raise ValueError('Actuals require attested FINAL status, matching game/team and postkickoff source capture')
    p=pd.read_csv(root/'PLAYER_FORECASTS.csv',dtype={'player_id':str});p=p[p.position.eq('RB')].copy();d=p.merge(a[ACT],on=KEY,how='left',validate='many_to_one');d['actual_missing']=d.carries.isna();d['error']=d['mean']-d.carries;d['absolute_error']=abs(d.error);known=d[~d.actual_missing].copy();metrics=[]
    for cohort,subset in [('all_RBs',known),('return_candidates',known[known.return_eligible]),('actual_15plus',known[known.carries>=15]),('questionable',known[known.report_status.eq('Questionable')])]:
        for model,q in subset.groupby('model'):
            metrics.append(dict(cohort=cohort,model=model,n=len(q),mae=q.absolute_error.mean(),bias=q.error.mean(),rmse=np.sqrt(np.mean(q.error**2)),coverage80=((q.carries>=q.p10)&(q.carries<=q.p90)).mean(),interval_width=(q.p90-q.p10).mean(),**{f'brier{x}':np.mean((q[f'p{x}plus']-(q.carries>=x))**2) for x in [10,15,20]}))
    missing=d[d.actual_missing][KEY].drop_duplicates();all_named=pd.read_csv(root/'PLAYER_FORECASTS.csv',dtype={'player_id':str})[KEY].drop_duplicates();unpred=a.merge(all_named,on=KEY,how='left',indicator=True).query('_merge=="left_only"').drop(columns='_merge');unpred=unpred[unpred.carries>0]
    ex=pd.read_csv(root/'EXCLUDED.csv',dtype={'player_id':str}) if (root/'EXCLUDED.csv').stat().st_size else pd.DataFrame(columns=KEY);excluded_actual=ex[KEY].merge(a,on=KEY,how='inner') if not ex.empty else pd.DataFrame(columns=ACT)
    quotes=[];bins=[];market_metrics=[];rejected=[]
    if odds:
        o=pd.read_csv(odds,dtype={'player_id':str},keep_default_na=False)
        if not set(ODDS)<=set(o) or o.duplicated(ODDS).any():raise ValueError('Odds missing columns or duplicated quote')
        idx=pd.read_csv(root/'DRAW_INDEX.csv',dtype={'player_id':str});rbids=set(p[KEY].itertuples(index=False,name=None));act=a.set_index(KEY).carries.to_dict();index=idx.set_index(KEY+['model']).to_dict('index')
        with np.load(root/'RAW_CARRY_DRAWS.npz',allow_pickle=False) as raw:
            for qi,r in enumerate(o.itertuples(index=False)):
                qid=f'Q{qi+1:05d}';key=(r.game_id,r.team,r.player_id)
                try:
                    if key not in rbids:raise ValueError('No frozen RB forecast')
                    if r.market!='RUSH_ATTEMPTS' or r.side not in {'OVER','UNDER'}:raise ValueError('Only rush attempts OVER/UNDER supported')
                    line=float(r.line)
                    if not np.isfinite(line) or not 0<=line<=70 or line*2%1:raise ValueError('Line must be integer or half-integer 0–70')
                    if r.quote_type not in {'ARCHIVED','HYPOTHETICAL'}:raise ValueError('Invalid quote type')
                    if r.quote_type=='ARCHIVED' and (not r.source_url.startswith('https://') or not r.book.strip() or not ts(r.quote_utc)<=fr<kicks[r.game_id]):raise ValueError('Archived quote must have a real source and timestamp no later than freeze')
                    profit=price_profit(float(r.american_odds)) if str(r.american_odds).strip() else np.nan
                    if r.quote_type=='ARCHIVED' and not np.isfinite(profit):raise ValueError('Archived quote requires quoted price')
                except (ValueError,TypeError,KeyError) as exc:rejected.append(dict(quote_id=qid,**r._asdict(),reason=str(exc)));continue
                for model in MODELS:
                    ix=index[key+(model,)];z=raw[ix['array_key']][:,int(ix['column'])];win=z>line if r.side=='OVER' else z<line;push=z==line;pw=float(win.mean());pp=float(push.mean());pl=1-pw-pp;nonpush=pw/(pw+pl) if pw+pl>0 else np.nan;actual_carries=act.get(key,np.nan);result='UNKNOWN' if pd.isna(actual_carries) else 'PUSH' if actual_carries==line else 'WIN' if (actual_carries>line if r.side=='OVER' else actual_carries<line) else 'LOSS';brier=(nonpush-(result=='WIN'))**2 if result in {'WIN','LOSS'} and np.isfinite(nonpush) else np.nan;unit_return=profit if result=='WIN' else -1. if result=='LOSS' else 0. if result=='PUSH' else np.nan
                    quotes.append(dict(quote_id=qid,**r._asdict(),model=model,actual_carries=actual_carries,p_win=pw,p_push=pp,p_loss=pl,p_win_given_no_push=nonpush,break_even_nonpush=1/(1+profit) if np.isfinite(profit) else np.nan,ev_per_unit=pw*profit-pl if np.isfinite(profit) else np.nan,result=result,theoretical_unit_return=unit_return if np.isfinite(profit) else np.nan,brier_nonpush=brier))
        if quotes:
            q=pd.DataFrame(quotes);q['prob_bin']=pd.cut(q.p_win_given_no_push,bins=np.linspace(0,1,11),include_lowest=True).astype(str)
            valid=q[q.result.isin(['WIN','LOSS'])].copy();valid['won']=valid.result.eq('WIN')
            for (typ,model,side,b),x in valid.groupby(['quote_type','model','side','prob_bin']):bins.append(dict(quote_type=typ,model=model,side=side,prob_bin=b,n=len(x),mean_probability=x.p_win_given_no_push.mean(),actual_win_rate=x.won.mean(),brier=x.brier_nonpush.mean()))
            for (typ,model,side),x in q.groupby(['quote_type','model','side']):
                resolved=x[x.result.isin(['WIN','LOSS','PUSH'])];ev=resolved[resolved.ev_per_unit>0];market_metrics.append(dict(quote_type=typ,model=model,side=side,n_quotes=len(x),wins=(resolved.result=='WIN').sum(),losses=(resolved.result=='LOSS').sum(),pushes=(resolved.result=='PUSH').sum(),mean_brier_nonpush=x.brier_nonpush.mean(),positive_ev_resolved_quotes=len(ev),theoretical_profit_units=ev.theoretical_unit_return.sum() if len(ev) else np.nan,theoretical_roi=ev.theoretical_unit_return.mean() if len(ev) else np.nan))
    tables={'Forecast outcomes':d,'Carry metrics':pd.DataFrame(metrics),'Missing actuals':missing,'Unpredicted positive':unpred,'Excluded actuals':excluded_actual,'Archived quotes':pd.DataFrame([x for x in quotes if x['quote_type']=='ARCHIVED']),'Hypothetical quotes':pd.DataFrame([x for x in quotes if x['quote_type']=='HYPOTHETICAL']),'Quote calibration':pd.DataFrame(bins),'Market summary':pd.DataFrame(market_metrics),'Rejected quotes':pd.DataFrame(rejected)}
    for name,df in tables.items():df.to_csv(out/(name.replace(' ','_')+'.csv'),index=False)
    # Workbook is generated on the user's machine with the repository's existing dependency.
    with pd.ExcelWriter(out/'BIJAN_Postgame_Research.xlsx',engine='openpyxl') as writer:
        for name,df in tables.items():df.to_excel(writer,sheet_name=name,index=False);ws=writer.sheets[name];ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions
    shutil.copy2(actual,out/'ACTUAL_INPUT.csv');
    if odds:shutil.copy2(odds,out/'ODDS_INPUT.csv')
    write_json(out/'AUDIT_MANIFEST.json',dict(freeze_manifest_sha256=sha(root/'IMMUTABLE_MANIFEST.json'),stage=m['stage'],audited_utc=str(clock),missing_actuals=len(missing),unpredicted_positive=len(unpred),limitations=['Actual zero must be explicitly sourced; absent rows remain unknown','Archived prices are reviewer-attested and not independently authenticated','Quote timestamp no later than freeze does not prove price still available at freeze','Pushes excluded from conditional Brier and win calibration; included in EV','Theoretical equal-stake returns, not actual bets; repeated/correlated quotes are not independent','Carries only; no rushing yards','No forecast files changed']))
    return tables
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--freeze',required=True);p.add_argument('--actual',required=True);p.add_argument('--odds');p.add_argument('--output',required=True);a=p.parse_args();audit(a.freeze,a.actual,a.output,a.odds)

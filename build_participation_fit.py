"""Reproduce V0366 participation fit from the user's historical bridge ZIP."""
import argparse, hashlib, json, zipfile
from pathlib import Path
import pandas as pd
from injury_engine import fit_participation

def build(src,out):
    with zipfile.ZipFile(src) as z:
        rd=lambda n:pd.read_csv(z.open(n+'.csv'),low_memory=False)
        s=rd('schedules').query('game_type=="REG"').copy();s['kickoff']=pd.to_datetime(s.gameday+' '+s.gametime).dt.tz_localize('America/New_York').dt.tz_convert('UTC');s=s.rename(columns={'home_team_canonical':'home','away_team_canonical':'away'})
        G=['season','week','team'];K=G+['player_id'];tg=pd.concat([s[['season','week','game_id','kickoff',x]].rename(columns={x:'team'}) for x in ('home','away')]);assert not tg.duplicated(G).any()
        def canon(d,id):return d.drop(columns='team').rename(columns={'team_canonical':'team',id:'player_id'})
        st=canon(rd('weekly_stats').query('season_type=="REG"'),'player_id')
        sn=canon(rd('snap_counts').query('game_type=="REG" and identity_status=="EXACT_ID_CROSSWALK"'),'gsis_id');sn['played']=(sn.offense_snaps+sn.defense_snaps+sn.st_snaps)>0
        played=set(sn.loc[sn.played,K].itertuples(index=False,name=None))|set(st.loc[(st.carries.abs()+st.targets.abs()+st.receptions.abs()+st.attempts.abs())>0,K].itertuples(index=False,name=None))
        covered=set(canon(rd('snap_game_coverage'),'unused')[G].itertuples(index=False,name=None))
        inj=canon(rd('injuries').query('game_type=="REG" and position=="RB" and season>=2021 and season<=2023'),'gsis_id').merge(tg,on=G,validate='many_to_one');inj['modified']=pd.to_datetime(inj.date_modified,utc=True,errors='coerce');inj=inj[inj.modified.notna()&(inj.modified<inj.kickoff)&(inj.modified>=inj.kickoff-pd.Timedelta(days=10))].copy();inj['status']=inj.report_status.fillna('No designation');inj['practice']=inj.practice_status.fillna('Unknown').replace({'\n':'Unknown'});inj['played']=[tuple(x) in played for x in inj[K].itertuples(index=False,name=None)];inj=inj[[tuple(x) in covered for x in inj[G].itertuples(index=False,name=None)]];assert not inj.duplicated(K).any();f=fit_participation(inj)
        obj={'classification':'RETROSPECTIVE_RESEARCH_FIT','seasons':[2021,2022,2023],'n':len(inj),'source_sha256':hashlib.sha256(Path(src).read_bytes()).hexdigest(),'global':f['global'],'status':f['status'],'practice':[dict(status=a,practice=b,p=v) for (a,b),v in sorted(f['practice'].items())],'counts':inj.groupby(['status','practice']).played.agg(['sum','count']).reset_index().to_dict('records')}
        Path(out).write_text(json.dumps(obj,indent=2));print('Fit observations:',len(inj))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('source');p.add_argument('output');a=p.parse_args();build(a.source,a.output)

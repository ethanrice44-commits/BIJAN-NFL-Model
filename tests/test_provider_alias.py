import datetime as dt
import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import pandas as pd
import roster_runner as r

class ProviderMatchingTests(unittest.TestCase):
    def test_order_and_kickoff(self):
        kickoff=dt.datetime(2026,12,6,18,tzinfo=dt.timezone.utc)
        g=dict(id='test-id',home={'alias':'CHI'},away={'alias':'JAC'},scheduled=r.iso(kickoff),status='scheduled')
        self.assertEqual(r.find_provider_matches([g],'CHI','JAX',kickoff),[g])
        self.assertEqual(r.parse_provider_game(g,'CHI','JAX',kickoff),'test-id')
        self.assertFalse(r.find_provider_matches([g],'JAX','CHI',kickoff))
        self.assertFalse(r.find_provider_matches([g],'CHI','JAX',kickoff+dt.timedelta(minutes=16)))
        self.assertEqual(r.canonical_team('LAR'),r.canonical_team('LA'))
        self.assertEqual(r.canonical_team('WSH'),r.canonical_team('WAS'))
    def test_roster_alias_maps_to_nflverse_team(self):
        now,game,candidates,source=r.sample_games()
        for p in candidates:
            if p['team']=='EXH':p['team']='JAX'
        source['home']['alias']='JAC'
        stats=r.merge_provider_status(candidates,source,now,now+dt.timedelta(minutes=75))
        self.assertIn('JAX',stats)
        self.assertEqual(stats['JAX']['n_deactivated'],1)
        self.assertEqual(sum(p['availability']=='CONFIRMED_PROVIDER_INACTIVE' for p in candidates if p['team']=='JAX'),1)
    def test_missing_schedule_schema(self):
        with self.assertRaises(ValueError):r.sr_games({'weeks':[]})
    def fixture(self,event):
        now=dt.datetime(2026,12,6,17,tzinfo=dt.timezone.utc)
        sch=pd.DataFrame([dict(game_id='2026_13_JAX_CHI',season='2026',gameday='2026-12-06',gametime='13:00',home_team='CHI',away_team='JAX'),dict(game_id='2026_13_NYJ_BUF',season='2026',gameday='2026-12-06',gametime='13:00',home_team='BUF',away_team='NYJ')])
        roster=[];depth=[]
        for team in ('CHI','JAX','BUF','NYJ'):
            for i,pos in enumerate(('QB','QB','RB','RB')):
                pid=f'00-{len(roster)+1:07d}'
                roster.append(dict(team=team,gsis_id=pid,position=pos,full_name=f'{team} Test {i}',status='ACT'))
                depth.append(dict(team=team,gsis_id=pid,pos_abb=pos,pos_rank=i%2+1,dt='2026-12-05T16:00:00Z'))
        provider=dict(id='matched',home={'alias':'CHI'},away={'alias':'JAC'},scheduled='2026-12-06T18:00:00Z',status='scheduled')
        response=dict(id='matched',home={'alias':'CHI','players':[]},away={'alias':'JAC','players':[dict(name='JAX Test 2',position='RB',id='fixture',status='deactivated')]},status='scheduled')
        calls=[]
        def fetch(url,headers=None):
            calls.append(url)
            if url.endswith('games.csv'):return sch.to_csv(index=False).encode()
            if url.endswith('roster_2026.parquet'):return b'R'
            if url.endswith('depth_charts_2026.parquet'):return b'D'
            if url.endswith('schedule.json'):return json.dumps({'weeks':[{'games':[provider]}]}).encode()
            if url.endswith('roster.json'):return json.dumps(response).encode()
            raise AssertionError(url)
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'out'
            with patch.object(r,'utcnow',return_value=now),patch.object(r,'fetch_bytes',side_effect=fetch),patch.object(r.pd,'read_parquet',side_effect=lambda stream:pd.DataFrame(roster if stream.read()==b'R' else depth)),patch.dict(os.environ,{'GITHUB_EVENT_NAME':event,'BIJAN_SPORTRADAR_KEY':'synthetic'}),patch.object(sys,'argv',['runner','--mode','live','--output',str(out)]):r.main()
            games=pd.read_csv(out/'game_schedule.csv')
            self.assertTrue(pd.read_csv(out/'verified_players_for_engine.csv').empty)
            if event=='schedule':
                self.assertEqual(len(games),2)
                self.assertFalse(any('sportradar.com' in x for x in calls))
            else:
                self.assertEqual(set(games.id),{'2026_13_JAX_CHI'})
                audit=pd.read_csv(out/'PROVIDER_MATCH_AUDIT.csv')
                self.assertEqual(set(audit.result),{'BLOCKED','ROSTER_CAPTURED_REVIEW_REQUIRED'})
                self.assertEqual(sum('sportradar.com' in x for x in calls),2)
                pool=pd.read_csv(out/'candidate_pool.csv')
                self.assertEqual(pool.loc[pool.player_name.eq('JAX Test 2'),'availability'].iloc[0],'CONFIRMED_PROVIDER_INACTIVE')
    def test_manual_quarantines_unmatched_game(self):self.fixture('workflow_dispatch')
    def test_scheduled_runs_do_not_spend_provider_quota(self):self.fixture('schedule')

if __name__=='__main__':unittest.main()

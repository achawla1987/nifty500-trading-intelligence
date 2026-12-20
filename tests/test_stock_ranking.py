import unittest
from datetime import date,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import duckdb

from factor_engine import calculate_factors,structure_features
from multi_timeframe import adjusted_bars,completed_weekly_bars,weekly_snapshot,ema_series
from relative_strength import relative_return,stock_relative_strength
from stock_categories import classify
from stock_ranking import rank_stocks
from market_data import parse_archive


class DiscoveryTests(unittest.TestCase):
    def test_completed_week_never_uses_current_week(self):
        monday=date(2024,1,1)
        rows=[dict(date=monday+timedelta(days=i),open=100,high=120,low=99,close=100+i,volume=100) for i in range(12) if (monday+timedelta(days=i)).weekday()<5]
        bars=completed_weekly_bars(rows,date(2024,1,10))
        self.assertEqual(len(bars),1)
        self.assertEqual(bars[-1]['date'],date(2024,1,5))
        self.assertEqual(weekly_snapshot(rows,date(2024,1,10))['weekly_date'],'2024-01-05')

    def test_weekly_ema_seed_and_prior_high(self):
        values=list(range(1,42))
        ema=ema_series(values,10)
        self.assertIsNone(ema[8])
        self.assertAlmostEqual(ema[9],5.5)
        self.assertAlmostEqual(ema[10],5.5+2/11*(11-5.5))
        bars=[dict(open=100,high=101,low=99,close=100,volume=100) for _ in range(253)]
        bars[-1]['high']=200
        bars[-1]['close']=100
        features=structure_features(bars,{})
        self.assertEqual(features['prior_52w_high'],101)

    def test_split_conversion_and_unknown_event(self):
        rows=[dict(date=date(2024,1,1),open=100,high=101,low=99,close=100,volume=100),
              dict(date=date(2024,1,2),open=50,high=51,low=49,close=50,volume=200)]
        actions=[dict(ex_date=date(2024,1,2),type='split',face_value_from=10,face_value_to=5)]
        adjusted,issues=adjusted_bars(rows,actions)
        self.assertEqual(adjusted[0]['close'],50)
        self.assertEqual(adjusted[0]['volume'],200)
        self.assertEqual(issues,[])
        actions.append(dict(ex_date=date(2024,1,2),type='demerger'))
        _,issues=adjusted_bars(rows,actions)
        self.assertEqual(issues,[date(2024,1,2)])

    def test_split_on_missing_eq_bar_is_applied(self):
        rows=[dict(date=date(2024,1,1),open=100,high=101,low=99,close=100,volume=100),
              dict(date=date(2024,1,3),open=50,high=51,low=49,close=50,volume=200)]
        actions=[dict(ex_date=date(2024,1,2),type='split',face_value_from=10,face_value_to=5)]
        converted,issues=adjusted_bars(rows,actions)
        self.assertEqual(converted[0]['close'],50)
        self.assertEqual(converted[1]['close'],50)
        self.assertEqual(issues,[])

    def test_rs_uses_exact_past_benchmark_dates(self):
        rows=[dict(date=date(2024,1,1),close=100),dict(date=date(2024,1,2),close=110)]
        bench={date(2024,1,1):200,date(2024,1,2):210,date(2024,1,3):999}
        self.assertAlmostEqual(relative_return(rows,bench,1),100*(1.1/1.05-1))
        del bench[date(2024,1,2)]
        self.assertIsNone(relative_return(rows,bench,1))
        self.assertIsNone(stock_relative_strength(rows,{'Nifty 50':bench})['rs_nifty50_1m'])

    def test_missing_factors_do_not_receive_credit(self):
        cfg={'factor_weights':{'trend':25,'relative_strength':25,'momentum':20,'accumulation':15,'structure_volatility':15},
             'rs_neutral_band_pct':20,'momentum_scale_pct':20,'volume_expansion_min':1.5,'structure_distance_scale_pct':20}
        row=dict(close=100,ema20=90,ema50=80,ema200=70,rsi14=65,relative_volume=None,
                 delivery_pct=None,delivery_trend=None,nr4=False,nr7=False,bb_squeeze=False)
        bars=[dict(close=90,date=date(2024,1,1)),dict(close=100,date=date(2024,1,2))]
        result=calculate_factors(row,{'weekly_trend':'up','weekly_rsi14':60},{},{},bars,cfg)
        self.assertEqual(result['factor_scores']['relative_strength'],0)
        self.assertEqual(result['factor_scores']['accumulation'],0)
        self.assertLess(result['overall_score'],75)
        self.assertIn('NIFTY 500 12m relative strength',result['missing_components'])

    def test_historical_join_excludes_future_classification(self):
        con=duckdb.connect()
        con.execute('CREATE TABLE membership(symbol VARCHAR,valid_from DATE,valid_to DATE)')
        con.execute("INSERT INTO membership VALUES ('ABC','2020-01-01',NULL)")
        con.execute("INSERT INTO membership VALUES ('FUTURE','2023-01-01',NULL),('EXITED','2020-01-01','2022-01-01')")
        con.execute('CREATE TABLE latest_prices(symbol VARCHAR,date DATE,series VARCHAR,isin VARCHAR,open DOUBLE,high DOUBLE,low DOUBLE,close DOUBLE,volume BIGINT)')
        con.execute("INSERT INTO latest_prices VALUES ('ABC','2022-06-30','EQ','INE000A01000',100,102,99,101,1000)")
        con.execute('CREATE TABLE indicator_history(symbol VARCHAR,date DATE,ema20 DOUBLE,ema50 DOUBLE,ema200 DOUBLE,rsi14 DOUBLE,relative_volume DOUBLE,delivery_pct DOUBLE,delivery_trend DOUBLE,nr4 BOOLEAN,nr7 BOOLEAN,bb_squeeze BOOLEAN,unresolved_action BOOLEAN,atr14 DOUBLE,adr20 DOUBLE,bb_width DOUBLE)')
        con.execute("INSERT INTO indicator_history VALUES ('ABC','2022-06-30',95,90,80,60,1.5,50,2,false,false,false,false,2,3,5)")
        con.execute('CREATE TABLE actions(symbol VARCHAR,isin VARCHAR,ex_date DATE,type VARCHAR,ratio_num DOUBLE,ratio_den DOUBLE,face_value_from DOUBLE,face_value_to DOUBLE)')
        con.execute('CREATE TABLE delivery(symbol VARCHAR,date DATE,series VARCHAR,delivery_pct DOUBLE)')
        con.execute('CREATE VIEW latest_delivery AS SELECT * FROM delivery')
        con.execute('CREATE VIEW latest_actions AS SELECT * FROM actions')
        con.execute('CREATE TABLE symbol_history(symbol VARCHAR,isin VARCHAR,valid_from DATE,valid_to DATE)')
        con.execute('CREATE TABLE market_indices(index_name VARCHAR,date DATE,close DOUBLE)')
        con.execute("INSERT INTO market_indices VALUES ('Nifty 50','2022-06-30',100),('Nifty 50','2024-01-01',900)")
        con.execute('CREATE TABLE industry_snapshots(isin VARCHAR,company_name VARCHAR,industry VARCHAR,as_of_date DATE,pit_available_date DATE)')
        con.execute("INSERT INTO industry_snapshots VALUES ('INE000A01000','Past Name','Banks','2022-05-31','2022-06-10'),('INE000A01000','Future Name','IT - Software','2023-12-31','2024-01-10')")
        cfg={'factor_weights':{'trend':25,'relative_strength':25,'momentum':20,'accumulation':15,'structure_volatility':15},
             'rs_neutral_band_pct':20,'momentum_scale_pct':20,'volume_expansion_min':1.5,'structure_distance_scale_pct':20,
             'reject_unresolved_actions':True,'categories':{'strong_trend_min':85,'emerging_rsi_min':50,'emerging_rsi_max':75,
             'emerging_momentum_min':60,'rs_leader_3m_min_pct':5,'breakout_distance_pct':3,
             'consolidation_width_max_pct':12,'accumulation_relative_volume_min':1.5,'weakening_rsi_max':45}}
        rankings=rank_stocks('2022-06-30',con,cfg, universe_query="membership")
        self.assertEqual([x['symbol'] for x in rankings],['ABC'])
        result=rankings[0]
        self.assertEqual(result['company_name'],'Past Name')
        self.assertEqual(result['industry'],'Banks')
        self.assertIsNone(result['sector'])
        self.assertEqual(result['sector_index'],'Nifty Bank')
        con.close()

    def test_index_archive_optional_missing_and_alternate_date(self):
        header='Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value\n'
        body=('Nifty 50,04-06-2023,100,102,99,101\n'
              'Nifty 500,04-06-2023,200,202,199,201\n'
              'Nifty Healthcare Index,04-06-2023,-,-,-,-\n')
        with TemporaryDirectory() as temp:
            path=Path(temp)/'sample.csv';path.write_text(header+body)
            bars,warnings=parse_archive(path,date(2023,4,6))
            self.assertEqual(len(bars),2)
            self.assertTrue(any('nonnumeric close omitted' in x for x in warnings))
            path.write_text(header+body.replace('Nifty Healthcare Index,04-06-2023,-,-,-,-','Nifty Healthcare Index,04-06-2023,-,-,-,300'))
            bars,warnings=parse_archive(path,date(2023,4,6))
            self.assertEqual(len(bars),3)
            self.assertEqual(bars[-1][-1],'close_only')
            path.write_text(header+body.replace('Nifty 50,04-06-2023,100,102,99,101','Nifty 50,04-06-2023,-,-,-,-'))
            with self.assertRaises(ValueError):parse_archive(path,date(2023,4,6))


if __name__=='__main__':unittest.main()

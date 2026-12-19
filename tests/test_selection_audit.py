import csv
import unittest
from datetime import date,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from import_daily_supplements import import_csv
from ranking_quality import prepare_stock
from sector_mapping import load_mapping
from stock_ranking import isin_history_bridge


class SelectionAuditTests(unittest.TestCase):
    def test_mapping_is_dated_and_industry_based(self):
        old=load_mapping('2022-06-30')
        new=load_mapping('2026-10-30')
        self.assertEqual(old['Banks']['sector_index'],'Nifty Bank')
        self.assertEqual(old['Banks']['nse_sector'],'')
        self.assertEqual(new['Banks']['nse_sector'],'Financial Services')
        self.assertEqual(new['Auto Components']['sector_index'],'Nifty Auto')
        self.assertNotIn('Industrial Products',old)
        self.assertEqual(new['Industrial Products']['sector_index'],'')

    def test_post_action_recalculation_requires_clean_warmup_and_reacts_to_source_change(self):
        days=[];day=date(2024,1,1)
        while len(days)<260:
            if day.weekday()<5:days.append(day)
            day+=timedelta(days=1)
        raw=[dict(date=d,open=100+i/10,high=102+i/10,low=99+i/10,
                  close=101+i/10,volume=1000,delivery_pct=50) for i,d in enumerate(days)]
        actions=[dict(ex_date=days[0],type='demerger')]
        stored={'unresolved_action':True,'ema200':None}
        _,short,quality=prepare_stock(raw[:200],actions,stored,days[199])
        self.assertIsNone(short)
        self.assertEqual(quality['status'],'post_action_insufficient_warmup')
        _,ready,quality=prepare_stock(raw,actions,stored,days[-1])
        self.assertEqual(quality['status'],'post_action_recomputed')
        self.assertIsNotNone(ready['ema200'])
        raw[-1]['close']+=0.5
        _,changed,_=prepare_stock(raw,actions,stored,days[-1])
        self.assertNotEqual(ready['ema20'],changed['ema20'])
        self.assertIsNone(stored['ema200'])

    def test_completed_supplement_exports_are_idempotent_and_sourced(self):
        con=duckdb.connect()
        con.execute('CREATE TABLE delivery(date DATE,symbol VARCHAR,series VARCHAR,volume BIGINT,delivery_qty BIGINT,delivery_pct DOUBLE,source VARCHAR)')
        con.execute("INSERT INTO delivery VALUES ('2026-10-30','ABC','EQ',100,50,50,'base')")
        con.execute('CREATE TABLE actions(exchange VARCHAR,symbol VARCHAR,isin VARCHAR,company VARCHAR,ex_date DATE,record_date DATE,type VARCHAR,ratio_num BIGINT,ratio_den BIGINT,cash_amount DOUBLE,face_value_from DOUBLE,face_value_to DOUBLE,raw_subject VARCHAR,source VARCHAR)')
        con.execute("INSERT INTO actions(exchange,symbol,ex_date,type,raw_subject,source) VALUES ('NSE','ABC','2026-10-30','dividend','test','base')")
        with TemporaryDirectory() as temp:
            delivery=Path(temp)/'delivery.csv'
            delivery.write_text('date,symbol,series,volume,delivery_qty,delivery_pct\n2026-11-02,ABC,EQ,100,40,40\n')
            self.assertEqual(import_csv(delivery,'delivery','NSE completed export',con),1)
            self.assertEqual(import_csv(delivery,'delivery','NSE completed export',con),0)
            self.assertEqual(con.execute("SELECT count(*) FROM latest_delivery WHERE date='2026-11-02'").fetchone()[0],1)
            delivery.write_text('date,symbol,series,volume,delivery_qty,delivery_pct\n2026-11-03,ABC,EQ,100,40,90\n')
            with self.assertRaises(ValueError):import_csv(delivery,'delivery','NSE completed export',con)
            actions=Path(temp)/'actions.csv'
            actions.write_text('ex_date,symbol,type,raw_subject,face_value_from,face_value_to\n2026-11-03,ABC,split,2-for-1,10,5\n')
            self.assertEqual(import_csv(actions,'actions','NSE action export',con),1)
            self.assertEqual(con.execute("SELECT count(*) FROM latest_actions WHERE ex_date='2026-11-03'").fetchone()[0],1)
        con.close()

    def test_isin_bridge_uses_only_dated_aliases(self):
        con=duckdb.connect()
        con.execute('CREATE TABLE latest_prices(symbol VARCHAR,isin VARCHAR,date DATE,series VARCHAR,open DOUBLE,high DOUBLE,low DOUBLE,close DOUBLE,volume BIGINT)')
        con.execute('CREATE TABLE latest_delivery(symbol VARCHAR,date DATE,series VARCHAR,delivery_pct DOUBLE)')
        con.execute('CREATE TABLE symbol_history(symbol VARCHAR,isin VARCHAR,valid_from DATE,valid_to DATE)')
        days=[];day=date(2024,1,1)
        while len(days)<260:
            if day.weekday()<5:days.append(day)
            day+=timedelta(days=1)
        con.execute('INSERT INTO symbol_history VALUES (?,?,?,?)',('OLD','INE000A01000',days[0],days[249]))
        con.execute('INSERT INTO symbol_history VALUES (?,?,?,?)',('NEW','INE000A01000',days[250],None))
        con.executemany('INSERT INTO latest_prices VALUES (?,?,?,?,?,?,?,?,?)',[
            ('OLD' if i<250 else 'NEW','INE000A01000',d,'EQ',100+i/10,102+i/10,99+i/10,101+i/10,1000)
            for i,d in enumerate(days)])
        rows,aliases=isin_history_bridge(con,'INE000A01000','NEW',days[-1])
        self.assertEqual(len(rows),260)
        self.assertEqual(aliases,['NEW','OLD'])
        _,indicator,quality=prepare_stock(rows,[],{'unresolved_action':False},days[-1],force_recompute=True)
        self.assertEqual(quality['status'],'isin_bridge_recomputed')
        self.assertIsNotNone(indicator['ema200'])
        con.close()

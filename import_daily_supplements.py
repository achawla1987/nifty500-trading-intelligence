"""Import completed, explicitly sourced delivery and corporate-action CSVs.

FYERS OHLCV continues through import_fyers.py. These overlays cover only
dates after the published 2026 source partitions and never fill absent data.
"""
import argparse
import hashlib
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb

ROOT=Path(__file__).resolve().parent
DB=ROOT/'data/nifty500.duckdb'


def ensure_views(con):
    con.execute("""CREATE TABLE IF NOT EXISTS export_delivery (
        date DATE,symbol VARCHAR,series VARCHAR,volume BIGINT,delivery_qty BIGINT,delivery_pct DOUBLE,
        source VARCHAR,source_hash VARCHAR,imported_at TIMESTAMPTZ,
        PRIMARY KEY(date,symbol,series))""")
    con.execute("""CREATE TABLE IF NOT EXISTS export_actions (
        exchange VARCHAR,symbol VARCHAR,isin VARCHAR,company VARCHAR,ex_date DATE,record_date DATE,
        type VARCHAR,ratio_num BIGINT,ratio_den BIGINT,cash_amount DOUBLE,
        face_value_from DOUBLE,face_value_to DOUBLE,raw_subject VARCHAR,source VARCHAR,
        source_hash VARCHAR,imported_at TIMESTAMPTZ,
        PRIMARY KEY(symbol,ex_date,type,raw_subject))""")
    con.execute("""CREATE OR REPLACE VIEW latest_delivery AS
        SELECT date,symbol,series,volume,delivery_qty,delivery_pct,source FROM delivery
        UNION ALL
        SELECT date,symbol,series,volume,delivery_qty,delivery_pct,source FROM export_delivery
        WHERE date>(SELECT max(date) FROM delivery)""")
    con.execute("""CREATE OR REPLACE VIEW latest_actions AS
        SELECT exchange,symbol,isin,company,ex_date,record_date,type,ratio_num,ratio_den,
               cash_amount,face_value_from,face_value_to,raw_subject,source FROM actions
        UNION ALL
        SELECT exchange,symbol,isin,company,ex_date,record_date,type,ratio_num,ratio_den,
               cash_amount,face_value_from,face_value_to,raw_subject,source FROM export_actions
        WHERE ex_date>(SELECT max(ex_date) FROM actions)""")


def _incoming(con,path,kind):
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    escaped=path.as_posix().replace("'","''")
    columns={r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_csv_auto('{escaped}',header=true)").fetchall()}
    needed={'date','symbol','volume','delivery_qty','delivery_pct'} if kind=='delivery' else {'ex_date','symbol','type','raw_subject'}
    if not needed.issubset(columns):raise ValueError(f'Missing {kind} columns: {sorted(needed-columns)}')
    return digest,escaped,columns


def import_csv(path,kind,source,con=None):
    if kind not in ('delivery','actions'):raise ValueError('kind must be delivery or actions')
    if not source or not source.strip():raise ValueError('Source attribution is required')
    path=Path(path)
    own=con is None
    if own:con=duckdb.connect(str(DB))
    try:
        ensure_views(con)
        con.execute('DROP TABLE IF EXISTS incoming_supplement')
        digest,escaped,cols=_incoming(con,path,kind)
        today=datetime.now(ZoneInfo('Asia/Kolkata')).date()
        if kind=='delivery':
            series="upper(trim(series))" if 'series' in cols else "'EQ'"
            con.execute(f"CREATE TEMP TABLE incoming_supplement AS SELECT CAST(date AS DATE) date,upper(trim(symbol)) symbol,{series} series,CAST(volume AS BIGINT) volume,CAST(delivery_qty AS BIGINT) delivery_qty,CAST(delivery_pct AS DOUBLE) delivery_pct FROM read_csv_auto('{escaped}',header=true)")
            bad=con.execute("""SELECT count(*) FROM incoming_supplement WHERE date>=? OR date<DATE '2020-01-01'
                OR symbol IS NULL OR symbol='' OR series IS NULL OR series='' OR volume IS NULL OR volume<0
                OR delivery_qty IS NULL OR delivery_qty<0 OR delivery_qty>volume
                OR delivery_pct IS NULL OR delivery_pct<0 OR delivery_pct>100
                OR (volume>0 AND abs(100.0*delivery_qty/volume-delivery_pct)>0.25)""",[today]).fetchone()[0]
            if bad:raise ValueError(f'{bad} invalid or incomplete delivery rows')
            if con.execute('SELECT count(*) FROM incoming_supplement WHERE date<=(SELECT max(date) FROM delivery)').fetchone()[0]:
                raise ValueError('Delivery export overlaps the published base data; review correction separately')
            duplicate=con.execute('SELECT count(*) FROM (SELECT date,symbol,series,count(*) n FROM incoming_supplement GROUP BY 1,2,3 HAVING n>1)').fetchone()[0]
            if duplicate:raise ValueError('Duplicate delivery keys')
            table='export_delivery';keys='t.date=i.date AND t.symbol=i.symbol AND t.series=i.series'
            differences='t.volume IS DISTINCT FROM i.volume OR t.delivery_qty IS DISTINCT FROM i.delivery_qty OR t.delivery_pct IS DISTINCT FROM i.delivery_pct'
            insert="INSERT INTO export_delivery SELECT i.*,?, ?,now() FROM incoming_supplement i ANTI JOIN export_delivery t ON t.date=i.date AND t.symbol=i.symbol AND t.series=i.series"
        else:
            def field(name,typ='VARCHAR'):
                return f'TRY_CAST({name} AS {typ})' if name in cols else f'NULL::{typ}'
            con.execute(f"""CREATE TEMP TABLE incoming_supplement AS SELECT
                {field('exchange')} exchange,upper(trim(symbol)) symbol,{field('isin')} isin,
                {field('company')} company,CAST(ex_date AS DATE) ex_date,{field('record_date','DATE')} record_date,
                lower(trim(type)) type,{field('ratio_num','BIGINT')} ratio_num,{field('ratio_den','BIGINT')} ratio_den,
                {field('cash_amount','DOUBLE')} cash_amount,{field('face_value_from','DOUBLE')} face_value_from,
                {field('face_value_to','DOUBLE')} face_value_to,trim(raw_subject) raw_subject
                FROM read_csv_auto('{escaped}',header=true)""")
            bad=con.execute("""SELECT count(*) FROM incoming_supplement WHERE ex_date>=? OR ex_date<DATE '2020-01-01'
                OR symbol IS NULL OR symbol='' OR type IS NULL OR type='' OR raw_subject IS NULL OR raw_subject=''
                OR (ratio_num IS NOT NULL AND ratio_num<=0) OR (ratio_den IS NOT NULL AND ratio_den<=0)
                OR (face_value_from IS NOT NULL AND face_value_from<=0)
                OR (face_value_to IS NOT NULL AND face_value_to<=0)""",[today]).fetchone()[0]
            if bad:raise ValueError(f'{bad} invalid or incomplete action rows')
            if con.execute('SELECT count(*) FROM incoming_supplement WHERE ex_date<=(SELECT max(ex_date) FROM actions)').fetchone()[0]:
                raise ValueError('Action export overlaps the published base data; review correction separately')
            duplicate=con.execute('SELECT count(*) FROM (SELECT symbol,ex_date,type,raw_subject,count(*) n FROM incoming_supplement GROUP BY 1,2,3,4 HAVING n>1)').fetchone()[0]
            if duplicate:raise ValueError('Duplicate action keys')
            table='export_actions';keys='t.symbol=i.symbol AND t.ex_date=i.ex_date AND t.type=i.type AND t.raw_subject=i.raw_subject'
            differences=' OR '.join(f't.{field} IS DISTINCT FROM i.{field}' for field in
                ('exchange','isin','company','record_date','ratio_num','ratio_den','cash_amount','face_value_from','face_value_to'))
            insert="""INSERT INTO export_actions SELECT i.*,?, ?,now() FROM incoming_supplement i
                ANTI JOIN export_actions t ON t.symbol=i.symbol AND t.ex_date=i.ex_date
                  AND t.type=i.type AND t.raw_subject=i.raw_subject"""
        conflicts=con.execute(f'SELECT count(*) FROM {table} t JOIN incoming_supplement i ON {keys} WHERE {differences}').fetchone()[0]
        if conflicts:raise ValueError(f'{conflicts} existing {kind} rows differ; reconcile separately')
        count=con.execute(f'SELECT count(*) FROM incoming_supplement i ANTI JOIN {table} t ON {keys}').fetchone()[0]
        con.execute('BEGIN')
        try:
            con.execute(insert,[source.strip(),digest])
            con.execute('COMMIT')
        except Exception:
            con.execute('ROLLBACK');raise
        con.execute('DROP TABLE incoming_supplement')
        return count
    finally:
        con.execute('DROP TABLE IF EXISTS incoming_supplement')
        if own:con.close()


if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--init',action='store_true')
    ap.add_argument('--delivery',type=Path);ap.add_argument('--actions',type=Path)
    ap.add_argument('--source',help='Exact source name for supplied exports')
    args=ap.parse_args()
    if args.init:
        con=duckdb.connect(str(DB));ensure_views(con);con.close()
    for kind,path in [('delivery',args.delivery),('actions',args.actions)]:
        if path:print(kind,import_csv(path,kind,args.source))

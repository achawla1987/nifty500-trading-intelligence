"""Resumable official NSE index archive and dated industry snapshot import."""
import argparse
import csv
import hashlib
import io
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import requests

ROOT = Path(__file__).resolve().parent
DB = ROOT / 'data/nifty500.duckdb'
RAW = ROOT / 'data/raw/index_archives'
OUT = ROOT / 'data/market_indices'
INDUSTRY = ROOT / 'data/raw/industry/pit_nifty_500.parquet'
PIT_URL = 'https://raw.githubusercontent.com/prathmeshgupta/nifty-pit-universe/main/output/pit_nifty_500.parquet'
PIT_BLOB_SHA = '37e5ca39ddb15ea1b8b640e61436db0c78f1ed60'
INDEX_NAMES = ('Nifty 50','Nifty 500','Nifty Bank','Nifty IT','Nifty Auto',
               'Nifty Pharma','Nifty FMCG','Nifty Metal','Nifty Realty',
               'Nifty Energy','Nifty Media','Nifty PSE','Nifty PSU Bank',
               'Nifty Private Bank','Nifty Financial Services','Nifty Healthcare Index',
               'Nifty Chemicals','Nifty Consumer Durables','Nifty Oil & Gas',
               'Nifty Retail','Nifty Telecommunications')


def archive_url(day):
    return f'https://archives.nseindia.com/content/indices/ind_close_all_{day:%d%m%Y}.csv'


def fetch(day, refresh=False):
    target = RAW / str(day.year) / f'{day:%Y%m%d}.csv'
    if target.exists() and target.stat().st_size and not refresh:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    response = requests.get(archive_url(day), headers={'User-Agent':'Mozilla/5.0'}, timeout=30)
    response.raise_for_status()
    if not response.content.startswith(b'Index Name,'):
        raise ValueError(f'Unexpected archive response for {day}')
    tmp = target.with_suffix('.part')
    tmp.write_bytes(response.content)
    tmp.replace(target)
    return target


def parse_archive(path, day):
    raw = path.read_bytes()
    rows = list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
    fields = {k.lower().strip():k for k in rows[0]} if rows else {}
    def get(row, *names):
        for name in names:
            key = fields.get(name.lower())
            if key is not None: return row[key]
        return None
    result=[]; seen=set(); warnings=[]
    for r in rows:
        name = (get(r,'Index Name') or '').strip()
        if name not in INDEX_NAMES: continue
        date_text = (get(r,'Index Date') or '').strip()
        if datetime.strptime(date_text,'%d-%m-%Y').date() != day:
            if datetime.strptime(date_text,'%m-%d-%Y').date() == day:
                warnings.append(f'{name}: archive used month-day-year date text')
            else:
                raise ValueError(f'Archive date mismatch in {path}')
        try: cl=float(get(r,'Closing Index Value','Closing'))
        except (ValueError,TypeError):
            if name in ('Nifty 50','Nifty 500'):raise ValueError(f'Core index has nonnumeric close {name} {day}')
            warnings.append(f'{name}: nonnumeric close omitted');continue
        try:
            op=float(get(r,'Open Index Value','Open'))
            hi=float(get(r,'High Index Value','High'))
            lo=float(get(r,'Low Index Value','Low'))
            quality='full_ohlc'
        except (ValueError,TypeError):
            if name in ('Nifty 50','Nifty 500'):raise ValueError(f'Core index has nonnumeric OHLC {name} {day}')
            op=hi=lo=None;quality='close_only'
            warnings.append(f'{name}: close-only row retained')
        if name in seen or cl<=0 or (quality=='full_ohlc' and (lo<=0 or not lo<=op<=hi or not lo<=cl<=hi)):
            raise ValueError(f'Duplicate or invalid index bar {name} {day}')
        seen.add(name)
        result.append((day.isoformat(),name,op,hi,lo,cl,archive_url(day),hashlib.sha256(raw).hexdigest(),quality))
    if 'Nifty 50' not in seen or 'Nifty 500' not in seen:
        raise ValueError(f'Core index missing from {path}')
    return result,warnings


def download_industry(refresh=False):
    INDUSTRY.parent.mkdir(parents=True,exist_ok=True)
    if INDUSTRY.exists() and INDUSTRY.stat().st_size and not refresh:
        raw=INDUSTRY.read_bytes()
        blob=hashlib.sha1(f'blob {len(raw)}\0'.encode()+raw).hexdigest()
        if blob != PIT_BLOB_SHA:raise ValueError('Cached industry snapshot differs from reviewed Git blob')
        return
    response=requests.get(PIT_URL,timeout=45)
    response.raise_for_status()
    if not response.content.startswith(b'PAR1'):
        raise ValueError('Industry snapshot is not Parquet')
    blob=hashlib.sha1(f'blob {len(response.content)}\0'.encode()+response.content).hexdigest()
    if blob != PIT_BLOB_SHA:raise ValueError('Industry snapshot changed; review source before import')
    tmp=INDUSTRY.with_suffix('.part');tmp.write_bytes(response.content);tmp.replace(INDUSTRY)


def build(refresh=False,workers=12,through=None):
    OUT.mkdir(parents=True,exist_ok=True)
    db=duckdb.connect(str(DB))
    stock_days=[r[0] for r in db.execute("SELECT DISTINCT date FROM latest_prices WHERE date>=DATE '2020-01-01' ORDER BY date").fetchall()]
    days=set(stock_days)
    if through is not None:
        cutoff=date.fromisoformat(str(through));cursor=max(stock_days)+timedelta(days=1)
        if cutoff>=date.today():raise ValueError('--through must be before the current local date; only completed sessions are allowed')
        while cursor<=cutoff:
            if cursor.weekday()<5:days.add(cursor)
            cursor+=timedelta(days=1)
    for cached in RAW.glob('*/*.csv'):
        try:days.add(datetime.strptime(cached.stem,'%Y%m%d').date())
        except ValueError:pass
    failures=[];missing_archive_weekdays=[];paths={}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures={pool.submit(fetch,day,refresh):day for day in sorted(days)}
        for future in as_completed(futures):
            day=futures[future]
            try: paths[day]=future.result()
            except requests.HTTPError as exc:
                if exc.response is not None and exc.response.status_code==404 and day not in stock_days:
                    missing_archive_weekdays.append(str(day))
                else:failures.append((str(day),str(exc)))
            except Exception as exc: failures.append((str(day),str(exc)))
    values=[]; warning_counts={}
    for day,path in sorted(paths.items()):
        try:
            parsed,warnings=parse_archive(path,day);values.extend(parsed)
            for item in warnings:warning_counts[item]=warning_counts.get(item,0)+1
        except Exception as exc: failures.append((str(day),str(exc)))
    if not values: raise RuntimeError('No validated official index bars')
    db.execute('CREATE TEMP TABLE stage_index (date DATE,index_name VARCHAR,open DOUBLE,high DOUBLE,low DOUBLE,close DOUBLE,source_url VARCHAR,source_sha256 VARCHAR,bar_quality VARCHAR)')
    db.executemany('INSERT INTO stage_index VALUES (?,?,?,?,?,?,?,?,?)',values)
    tmp=(OUT/'official_daily.parquet.tmp').as_posix().replace("'","''")
    final=OUT/'official_daily.parquet'
    db.execute(f"COPY (SELECT *, 'NSE index daily archive' AS source FROM stage_index ORDER BY date,index_name) TO '{tmp}' (FORMAT PARQUET,COMPRESSION ZSTD)")
    (OUT/'official_daily.parquet.tmp').replace(final)
    db.execute(f"CREATE OR REPLACE VIEW market_indices AS SELECT * FROM read_parquet('{final.as_posix().replace(chr(39),chr(39)*2)}')")
    download_industry(refresh)
    schema=[x[0] for x in db.execute(f"DESCRIBE SELECT * FROM read_parquet('{INDUSTRY.as_posix()}')").fetchall()]
    required={'as_of_date','pit_available_date','isin','company_name','industry'}
    if not required.issubset(schema):raise ValueError(f'Industry snapshot schema missing {required-set(schema)}')
    # pit_available_date is the source's stated publication deadline, not a
    # verified actual publication timestamp; this remains a quality flag.
    db.execute(f"CREATE OR REPLACE VIEW industry_snapshots AS SELECT * EXCLUDE(as_of_date,pit_available_date), TRY_CAST(as_of_date AS DATE) AS as_of_date, TRY_CAST(pit_available_date AS DATE) AS pit_available_date FROM read_parquet('{INDUSTRY.as_posix()}') WHERE TRY_CAST(as_of_date AS DATE)>=DATE '2020-01-01'")
    coverage=db.execute('SELECT index_name,count(*) bars,min(date),max(date) FROM market_indices GROUP BY 1 ORDER BY 1').fetchall()
    db.close()
    report={'generated_utc':datetime.now(timezone.utc).isoformat(),'stock_sessions':len(stock_days),
            'candidate_index_dates':len(days),'missing_archive_weekdays':sorted(missing_archive_weekdays),
            'expected_sessions':len(stock_days),
            'downloaded_sessions':len(paths),'parsed_bars':len(values),'failures':failures,
            'source_format_warnings':warning_counts,
            'index_coverage':[(n,c,str(a),str(b)) for n,c,a,b in coverage],
            'industry_source':PIT_URL,'industry_blob_sha':PIT_BLOB_SHA,
            'industry_file_sha256':hashlib.sha256(INDUSTRY.read_bytes()).hexdigest(),
            'industry_publication_caveat':'pit_available_date is stated deadline, not verified publication timestamp'}
    (OUT/'validation.json').write_text(json.dumps(report,indent=2))
    return report


if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--refresh',action='store_true');ap.add_argument('--workers',type=int,default=12)
    ap.add_argument('--through',help='Fetch official index archives through this completed date (YYYY-MM-DD)')
    args=ap.parse_args(); print(json.dumps(build(args.refresh,args.workers,args.through),indent=2))

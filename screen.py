"""Historical point-in-time NIFTY 500 scanner. No execution or UI."""
import argparse
import csv
import json
from collections import defaultdict
from datetime import date
from pathlib import Path
import duckdb
from strategies import STRATEGIES, score

ROOT = Path(__file__).resolve().parent
FIELDS = ['date','symbol','strategy','status','rank','score','missing_score_components','setup_date','confirmation_date','explanation','rejection_reasons']


def screen(on_date, config, con):
    day = str(on_date)
    if con.execute('SELECT count(*) FROM (SELECT DISTINCT date FROM latest_prices WHERE date=?)',[day]).fetchone()[0] == 0:
        raise ValueError(f'{day} is not an available trading date')
    universe = [r[0] for r in con.execute('SELECT DISTINCT symbol FROM membership WHERE valid_from<=? AND (valid_to IS NULL OR valid_to>?) ORDER BY symbol',[day,day]).fetchall()]
    # Ranking history is read only through the requested date. EQ is the
    # stock series supported by the current indicator store.
    query = """WITH eligible AS (SELECT DISTINCT symbol FROM membership WHERE valid_from<=? AND (valid_to IS NULL OR valid_to>?)),
    history AS (SELECT i.*,p.open,p.high,p.low,p.close,p.volume,
       row_number() OVER(PARTITION BY i.symbol ORDER BY i.date DESC) AS rn
       FROM indicator_history i JOIN latest_prices p ON i.symbol=p.symbol AND i.date=p.date AND p.series='EQ'
       JOIN eligible e ON e.symbol=i.symbol WHERE i.date<=?)
    SELECT * EXCLUDE(rn) FROM history WHERE rn<=30 ORDER BY symbol,date"""
    cursor = con.execute(query,[day,day,day])
    columns = [x[0] for x in cursor.description]
    grouped = defaultdict(list)
    for values in cursor.fetchall():
        item = dict(zip(columns,values))
        grouped[item['symbol']].append(item)
    results=[]
    for symbol in universe:
        rows=grouped.get(symbol,[])
        if not rows or str(rows[-1]['date']) != day:
            for name,cfg in config.items():
                if name in STRATEGIES and cfg.get('enabled',True):
                    results.append(dict(date=day,symbol=symbol,strategy=name,status='rejected',score=0,missing_score_components='all',setup_date='',confirmation_date='',explanation='',rejection_reasons='missing EQ price or indicators on date'))
            continue
        current=rows[-1]
        value,missing=score(current,config['scoring'])
        for name,strategy in STRATEGIES.items():
            if not config[name].get('enabled',True): continue
            if config.get('reject_unresolved_actions',True) and current['unresolved_action']:
                status='rejected'; reasons=['unresolved corporate action']; setup=None; confirmation=None
            else:
                decision=strategy(rows,config[name])
                status=decision.status; reasons=decision.reasons
                setup=decision.setup_date; confirmation=decision.confirmation_date
            results.append(dict(date=day,symbol=symbol,strategy=name,status=status,score=value,
                missing_score_components='; '.join(missing),setup_date=setup or '',confirmation_date=confirmation or '',
                explanation='; '.join(reasons) if status!='rejected' else '',
                rejection_reasons='; '.join(reasons) if status=='rejected' else ''))
    qualified=sorted((r for r in results if r['status']!='rejected'),key=lambda r:(-r['score'],r['symbol'],r['strategy']))
    for rank,row in enumerate(qualified,1):row['rank']=rank
    for row in results:row.setdefault('rank','')
    return results


def write_outputs(rows, on_date, root):
    root.mkdir(parents=True,exist_ok=True)
    with (root/'all_results.csv').open('w',newline='',encoding='utf8') as handle:
        writer=csv.DictWriter(handle,fieldnames=FIELDS);writer.writeheader();writer.writerows(rows)
    accepted=[r for r in rows if r['status']!='rejected']
    accepted.sort(key=lambda r:r['rank'])
    for filename,data in [('ranked.csv',accepted)]+[(name+'.csv',[r for r in accepted if r['strategy']==name]) for name in STRATEGIES]:
        with (root/filename).open('w',newline='',encoding='utf8') as handle:
            writer=csv.DictWriter(handle,fieldnames=FIELDS);writer.writeheader();writer.writerows(data)
    con=duckdb.connect()
    csv_path=(root/'all_results.csv').as_posix().replace("'","''")
    parquet_path=(root/'all_results.parquet').as_posix().replace("'","''")
    con.execute(f"COPY (SELECT * FROM read_csv_auto('{csv_path}',header=true,all_varchar=true)) TO '{parquet_path}' (FORMAT PARQUET,COMPRESSION ZSTD)")
    con.close()


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('date',nargs='?',default=None)
    ap.add_argument('--config',type=Path,default=ROOT/'strategy_config.json')
    args=ap.parse_args()
    config=json.loads(args.config.read_text(encoding='utf8'))
    con=duckdb.connect(str(ROOT/'data'/'nifty500.duckdb'),read_only=True)
    day=args.date or str(con.execute('SELECT max(date) FROM latest_prices').fetchone()[0])
    rows=screen(day,config,con)
    con.close()
    path=ROOT/'data'/'screens'/day
    write_outputs(rows,day,path)
    print(json.dumps({'date':day,'eligible':len(set(r['symbol'] for r in rows)),'confirmed':sum(r['status']=='confirmed' for r in rows),'setups':sum(r['status']=='setup' for r in rows),'output':str(path)}))

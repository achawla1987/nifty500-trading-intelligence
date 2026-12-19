"""Audit missing held-position bars and stale valuation without changing baseline."""
import csv
import json
from collections import Counter
from pathlib import Path
import duckdb

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'data'/'forensics'


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    con=duckdb.connect(str(ROOT/'data'/'nifty500.duckdb'),read_only=True)
    trades=(ROOT/'data'/'backtests'/'combined'/'trades.csv').as_posix().replace("'","''")
    curve=(ROOT/'data'/'backtests'/'combined'/'equity_curve.csv').as_posix().replace("'","''")
    sql=f"""WITH t AS (SELECT symbol,CAST(entry_date AS DATE) entered,CAST(exit_date AS DATE) exited FROM read_csv_auto('{trades}',header=true)),
      sessions AS (SELECT DISTINCT date FROM prices),
      held AS (SELECT t.symbol,s.date FROM t JOIN sessions s ON s.date>=t.entered AND s.date<t.exited)
      SELECT h.symbol,h.date FROM held h LEFT JOIN prices p ON h.symbol=p.symbol AND h.date=p.date AND p.series='EQ' WHERE p.symbol IS NULL ORDER BY h.symbol,h.date"""
    missing=con.execute(sql).fetchall()
    with (OUT/'closed_position_missing_bars.csv').open('w',newline='') as f:
        w=csv.writer(f);w.writerow(['symbol','date']);w.writerows(missing)
    counts=Counter(x[0] for x in missing)
    baseline=list(csv.DictReader((ROOT/'data'/'backtests'/'combined'/'equity_curve.csv').open()))
    stale=[r for r in baseline if int(r['missing_position_bars'])>0]
    observed=[]
    for symbol,day in missing:
        held=con.execute(f"SELECT CAST(shares AS DOUBLE) FROM read_csv_auto('{trades}',header=true) WHERE symbol=? AND CAST(entry_date AS DATE)<=? AND CAST(exit_date AS DATE)>? LIMIT 1",[symbol,day,day]).fetchone()
        be=con.execute("SELECT series,close FROM prices WHERE symbol=? AND date=? AND series IN ('BE','BZ') ORDER BY series LIMIT 1",[symbol,day]).fetchone()
        prior=con.execute("SELECT close FROM prices WHERE symbol=? AND date<? AND series='EQ' ORDER BY date DESC LIMIT 1",[symbol,day]).fetchone()
        if held and be and prior:
            observed.append({'date':str(day),'symbol':symbol,'shares':held[0],
                'last_EQ_close':prior[0],'actual_series':be[0],'actual_close':be[1],
                'baseline_stale_position_value':held[0]*prior[0],
                'observed_position_value':held[0]*be[1],
                'direct_valuation_difference':held[0]*(be[1]-prior[0])})
    with (OUT/'stale_price_impact.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(observed[0]));w.writeheader();w.writerows(observed)
    with (OUT/'stale_equity_dates.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['date','baseline_marked_equity','cash','stale_positions','verified_equity'])
        w.writeheader()
        for r in stale:
            w.writerow({'date':r['date'],'baseline_marked_equity':r['equity'],'cash':r['cash'],
                'stale_positions':r['missing_position_bars'],'verified_equity':''})
    summary={'reported_missing_position_bars':sum(int(x['missing_position_bars']) for x in baseline),
        'dates_with_stale_marks':len(stale),'closed_trade_missing_bars':len(missing),
        'closed_trade_symbols':counts.most_common(25),
        'actual_BE_BZ_bars_found':len(observed),
        'direct_valuation_difference_min':min(x['direct_valuation_difference'] for x in observed),
        'direct_valuation_difference_max':max(x['direct_valuation_difference'] for x in observed),
        'unexplained_by_closed_trades':sum(int(x['missing_position_bars']) for x in baseline)-len(missing),
        'policy':'For held positions, use same-date EQ or BE/BZ exchange bars. If every series is absent, flag valuation unverified and retain the last observed mark only as a labelled reference. Never substitute zero.'}
    (OUT/'data_quality_summary.json').write_text(json.dumps(summary,indent=2))
    con.close();print(json.dumps(summary,indent=2))


if __name__=='__main__':main()

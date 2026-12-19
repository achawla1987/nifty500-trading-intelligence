"""Monthly, symbol and re-entry frequency diagnostics for saved trades."""
import csv
from collections import Counter,defaultdict
from pathlib import Path
import duckdb

ROOT=Path(__file__).resolve().parent


def load(name):
    with (ROOT/'data'/'backtests'/name/'trades.csv').open(newline='',encoding='utf8') as f:
        return list(csv.DictReader(f))


def main():
    con=duckdb.connect(str(ROOT/'data'/'nifty500.duckdb'),read_only=True)
    dates=[str(x[0]) for x in con.execute('SELECT DISTINCT date FROM prices ORDER BY date').fetchall()]
    index={d:i for i,d in enumerate(dates)};con.close()
    allrows=[]
    independent={name:load(name) for name in ('nr_breakout','rsi_momentum','adr_expansion')}
    signal_overlap=Counter((t['symbol'],t['signal_date']) for trades in independent.values() for t in trades)
    for name in (*independent,'combined'):
        trades=load(name)
        bymonth=defaultdict(list);bystock=defaultdict(list)
        for t in trades:
            bymonth[t['entry_date'][:7]].append(t);bystock[t['symbol']].append(t)
        for month,group in sorted(bymonth.items()):
            allrows.append(dict(portfolio=name,dimension='month',key=month,trades=len(group),
                mean_holding_sessions=sum(int(t['holding_sessions']) for t in group)/len(group),
                net_pnl=sum(float(t['net_pnl']) for t in group),
                stop_exits=sum('stop' in t['exit_reason'] for t in group),
                reentries_within_5_sessions='',after_stop_reentries_within_5_sessions='',overlapping_independent_signals=''))
        for stock,group in sorted(bystock.items()):
            group.sort(key=lambda t:t['entry_date'])
            repeats=0;stop_repeats=0
            for old,new in zip(group,group[1:]):
                gap=index.get(new['entry_date'],99999)-index.get(old['exit_date'],-99999)
                if 0<=gap<=5:
                    repeats+=1
                    if 'stop' in old['exit_reason']:stop_repeats+=1
            allrows.append(dict(portfolio=name,dimension='stock',key=stock,trades=len(group),
                mean_holding_sessions=sum(int(t['holding_sessions']) for t in group)/len(group),
                net_pnl=sum(float(t['net_pnl']) for t in group),
                stop_exits=sum('stop' in t['exit_reason'] for t in group),
                reentries_within_5_sessions=repeats,after_stop_reentries_within_5_sessions=stop_repeats,
                overlapping_independent_signals=sum(signal_overlap[(t['symbol'],t['signal_date'])]>1 for t in group)))
    with (ROOT/'TRADING_FREQUENCY.csv').open('w',newline='',encoding='utf8') as f:
        w=csv.DictWriter(f,fieldnames=list(allrows[0]));w.writeheader();w.writerows(allrows)
    print('wrote',len(allrows),'frequency rows')


if __name__=='__main__':main()

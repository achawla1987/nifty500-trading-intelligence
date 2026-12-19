"""Read-only diagnostics of preserved Phase 5 trades."""
import csv
import json
from collections import Counter, defaultdict, deque
from pathlib import Path
from statistics import median
from bisect import bisect_right
import duckdb
from cost_model import trade_cost

ROOT=Path(__file__).resolve().parent
SOURCE=ROOT/'data'/'backtests'
OUT=ROOT/'data'/'forensics'


def rows(path):
    with path.open(newline='',encoding='utf8') as f:return list(csv.DictReader(f))


def write(path,items):
    if not items:return
    with path.open('w',newline='',encoding='utf8') as f:
        w=csv.DictWriter(f,fieldnames=list(items[0]));w.writeheader();w.writerows(items)


def infer_entry_shares(paid, price, cost_config):
    high=max(1,int(paid/price)+1);low=1
    while low<high:
        mid=(low+high)//2
        debit=price*mid+trade_cost(price*mid,'buy',cost_config)
        if debit<paid:low=mid+1
        else:high=mid
    return min((low,max(1,low-1)),
        key=lambda n:abs(price*n+trade_cost(price*n,'buy',cost_config)-paid))


def enrich(trade, cfg, indicators, prices):
    t=dict(trade)
    shares=float(t['shares']);ep=float(t['entry_price']);xp=float(t['exit_price'])
    paid=float(t['entry_total'])
    original_shares=infer_entry_shares(paid,ep,cfg['costs'])
    t['entry_shares']=original_shares
    buy_gross=ep*original_shares;sell_gross=xp*shares
    t['gross_pnl']=sell_gross-buy_gross
    t['buy_cost']=trade_cost(buy_gross,'buy',cfg['costs'])
    t['sell_cost']=trade_cost(sell_gross,'sell',cfg['costs'])
    t['total_fees']=t['buy_cost']+t['sell_cost']
    t['entry_cost_reconciliation_error']=paid-buy_gross-t['buy_cost']
    t['net_pnl_float']=float(t['net_pnl'])
    indicator=indicators.get((t['symbol'],t['signal_date']))
    keys=('rsi14','ema20','ema50','ema200','nr4','nr7','relative_volume','adr5','adr20','delivery_pct','atr14','setup_nr4','setup_nr7','prior_adr_ratio')
    t.update(dict(zip(keys,indicator)) if indicator else {k:None for k in keys})
    symbol_prices=prices.get(t['symbol'],[])
    date_keys=[r[0] for r in symbol_prices]
    t['signal_close']=next((r[2] for r in symbol_prices if r[0]==t['signal_date']),None)
    t['entry_gap_pct']=100*(ep/t['signal_close']-1) if t['signal_close'] else None
    after=symbol_prices[bisect_right(date_keys,t['exit_date']):][:5]
    t['post_exit_5bar_max_high']=max((r[1] for r in after),default=None)
    t['post_exit_5bar_max_close']=max((r[2] for r in after),default=None)
    t['post_exit_5bar_upside_pct']=100*(t['post_exit_5bar_max_high']/xp-1) if t['post_exit_5bar_max_high'] and xp>0 else None
    return t


def summarize(group):
    pnl=[float(x['net_pnl']) for x in group]
    wins=[x for x in pnl if x>0];losses=[x for x in pnl if x<0]
    reasons=Counter(x['exit_reason'] for x in group)
    return dict(trades=len(group),wins=len(wins),losses=len(losses),win_rate=len(wins)/len(group) if group else None,
        average_win=sum(wins)/len(wins) if wins else None,average_loss=sum(losses)/len(losses) if losses else None,
        median_return_pct=median(float(x['return_pct']) for x in group) if group else None,
        average_holding_sessions=sum(int(x['holding_sessions']) for x in group)/len(group) if group else None,
        gross_pnl=sum(x['gross_pnl'] for x in group),net_pnl=sum(pnl),fees=sum(x['total_fees'] for x in group),
        stop_exits=sum(v for k,v in reasons.items() if 'stop' in k),target_exits=sum(v for k,v in reasons.items() if 'target' in k),
        timed_exits=reasons.get('max_holding_next_open',0),trend_exits=reasons.get('trend_reversal_next_open',0),
        post_exit_5bar_upside_median_pct=median(x['post_exit_5bar_upside_pct'] for x in group if x['post_exit_5bar_upside_pct'] is not None) if any(x['post_exit_5bar_upside_pct'] is not None for x in group) else None)


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    cfg=json.loads((ROOT/'backtest_config.json').read_text())
    con=duckdb.connect(str(ROOT/'data'/'nifty500.duckdb'),read_only=True)
    originals={name:rows(SOURCE/name/'trades.csv') for name in ('nr_breakout','rsi_momentum','adr_expansion','combined')}
    symbols={t['symbol'] for group in originals.values() for t in group}
    keys={(t['symbol'],t['signal_date']) for group in originals.values() for t in group}
    indicators={}
    indicator_cursor=con.execute("SELECT symbol,date,rsi14,ema20,ema50,ema200,nr4,nr7,relative_volume,adr5,adr20,delivery_pct,atr14 FROM indicator_history ORDER BY symbol,date")
    previous=deque(maxlen=3);last_symbol=None
    for batch in iter(lambda: indicator_cursor.fetchmany(10000),[]):
        for symbol,day,*values in batch:
            if symbol!=last_symbol:previous.clear();last_symbol=symbol
            key=(symbol,str(day))
            if key in keys:
                prior=previous[-1] if previous else None
                ratio=prior[7]/prior[8] if prior and prior[7] is not None and prior[8] else None
                indicators[key]=values+[any(p[4] for p in previous),any(p[5] for p in previous),ratio]
            previous.append(values)
    con.execute("CREATE TEMP TABLE traded_symbols(symbol VARCHAR)")
    con.executemany("INSERT INTO traded_symbols VALUES (?)",[(s,) for s in symbols])
    prices=defaultdict(list)
    for symbol,day,high,close in con.execute("SELECT p.symbol,p.date,p.high,p.close FROM prices p JOIN traded_symbols t ON p.symbol=t.symbol WHERE p.series='EQ' ORDER BY p.symbol,p.date").fetchall():
        prices[symbol].append((str(day),high,close))
    summaries=[]
    for name in ('nr_breakout','rsi_momentum','adr_expansion','combined'):
        trades=[enrich(t,cfg,indicators,prices) for t in originals[name]]
        write(OUT/(name+'_trades_enriched.csv'),trades)
        summaries.append({'portfolio':name,**summarize(trades)})
        by_reason=defaultdict(list)
        for t in trades:by_reason[t['exit_reason']].append(t)
        write(OUT/(name+'_exit_reasons.csv'),[{'reason':k,**summarize(v)} for k,v in sorted(by_reason.items())])
        write(OUT/(name+'_largest_losses.csv'),sorted(trades,key=lambda t:float(t['net_pnl']))[:20])
    write(OUT/'trade_summary.csv',summaries)
    con.close()
    print(json.dumps(summaries,indent=2,default=str))


if __name__=='__main__':main()

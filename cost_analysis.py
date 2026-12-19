"""Decompose preserved fills into slippage and configured charge components."""
import csv
import json
from pathlib import Path
from collections import defaultdict

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'data'/'forensics'


def components(notional,side,c):
    brokerage=min(c['brokerage_cap_per_order'],notional*c['brokerage_bps']/10000)
    stt=notional*c[f'stt_{side}_bps']/10000
    exchange=notional*c['exchange_bps']/10000
    sebi=notional*c['sebi_bps']/10000
    stamp=notional*c['stamp_buy_bps']/10000 if side=='buy' else 0
    dp=c['dp_sell_flat'] if side=='sell' else 0
    gst=c['gst_rate']*(brokerage+exchange+sebi+dp)
    return dict(brokerage=brokerage,stt=stt,exchange=exchange,sebi=sebi,stamp=stamp,dp=dp,gst=gst)


def main():
    c=json.loads((ROOT/'backtest_config.json').read_text())
    rate=c['slippage_bps']/10000
    totals=[]; detail=[]
    for portfolio in ('nr_breakout','rsi_momentum','adr_expansion','combined'):
        with (OUT/(portfolio+'_trades_enriched.csv')).open(newline='',encoding='utf8') as f:
            trades=list(csv.DictReader(f))
        agg=defaultdict(float)
        for t in trades:
            shares=float(t['shares']);entry_shares=float(t['entry_shares']);entry=float(t['entry_price']);exit=float(t['exit_price'])
            buy=entry*entry_shares;sell=exit*shares
            fees={}
            for side,notional in (('buy',buy),('sell',sell)):
                for key,val in components(notional,side,c['costs']).items():fees[key]=fees.get(key,0)+val
            no_slip=exit/(1-rate)*shares-entry/(1+rate)*entry_shares
            after_slip=sell-buy
            after_brokerage=after_slip-fees['brokerage']
            after_statutory=after_brokerage-sum(fees[k] for k in ('stt','exchange','sebi','stamp'))
            after_all=after_statutory-fees['dp']-fees['gst']
            values=dict(portfolio=portfolio,symbol=t['symbol'],entry_date=t['entry_date'],
                before_slippage_and_fees=no_slip,after_slippage=after_slip,
                after_brokerage=after_brokerage,after_statutory=after_statutory,
                after_all=after_all,slippage_impact=no_slip-after_slip,**fees)
            detail.append(values)
            for key,val in values.items():
                if isinstance(val,(int,float)):agg[key]+=val
            agg['trades']+=1
            if no_slip>0 and after_all<=0:agg['positive_before_cost_negative_after']+=1
            agg['reconciliation_abs_error']+=abs(after_all-float(t['net_pnl']))
        totals.append({'portfolio':portfolio,**dict(agg)})
    for filename,items in [('cost_waterfall.csv',totals),('trade_cost_components.csv',detail)]:
        with (OUT/filename).open('w',newline='',encoding='utf8') as f:
            writer=csv.DictWriter(f,fieldnames=list(items[0]));writer.writeheader();writer.writerows(items)
    print(json.dumps(totals,indent=2))


if __name__=='__main__':main()

"""Group preserved trades by signal-date quality fields and score."""
import csv
from collections import defaultdict
from pathlib import Path
from statistics import median

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'data'/'forensics'


def number(value):
    try:return float(value) if value not in ('',None,'None') else None
    except ValueError:return None


def bucket(value,edges):
    if value is None:return 'missing'
    for i,edge in enumerate(edges):
        if value<edge:return f'<{edge}' if i==0 else f'{edges[i-1]}–<{edge}'
    return f'>={edges[-1]}'


def group_summary(items):
    pnl=[number(x['net_pnl']) for x in items]
    returns=[number(x['return_pct']) for x in items]
    return dict(trades=len(items),net_pnl=sum(pnl),win_rate=sum(x>0 for x in pnl)/len(pnl),
        median_return_pct=median(returns),average_return_pct=sum(returns)/len(returns),
        stop_rate=sum('stop' in x['exit_reason'] for x in items)/len(items),
        trend_exit_rate=sum('trend_reversal' in x['exit_reason'] for x in items)/len(items))


def main():
    grouped=[]
    for strategy in ('nr_breakout','rsi_momentum','adr_expansion','combined'):
        with (OUT/(strategy+'_trades_enriched.csv')).open(newline='',encoding='utf8') as f:
            trades=list(csv.DictReader(f))
        fields={
            'rsi_range':lambda t:bucket(number(t['rsi14']),[50,60,70,80]),
            'ema20_ema50_spread_pct':lambda t:bucket(100*(number(t['ema20'])/number(t['ema50'])-1) if number(t['ema20']) and number(t['ema50']) else None,[0,2,5,10]),
            'ema50_ema200_alignment':lambda t:'missing' if number(t['ema50']) is None or number(t['ema200']) is None else 'aligned' if number(t['ema50'])>number(t['ema200']) else 'not_aligned',
            'nr_type':lambda t:'prior_NR4+NR7' if t['setup_nr4']=='True' and t['setup_nr7']=='True' else 'prior_NR7' if t['setup_nr7']=='True' else 'prior_NR4' if t['setup_nr4']=='True' else 'none',
            'relative_volume':lambda t:bucket(number(t['relative_volume']),[1.2,1.5,2,3]),
            'adr5_adr20_ratio':lambda t:bucket(number(t['adr5'])/number(t['adr20']) if number(t['adr5']) is not None and number(t['adr20']) else None,[0.65,0.85,1,1.25]),
            'prior_adr_contraction_ratio':lambda t:bucket(number(t['prior_adr_ratio']),[0.65,0.75,0.85,1]),
            'delivery_pct':lambda t:bucket(number(t['delivery_pct']),[25,40,55,70]),
            'score':lambda t:bucket(number(t['signal_score']),[50,60,70,80,90]),
            'entry_gap_pct':lambda t:bucket(number(t['entry_gap_pct']),[-2,0,2,5]),
            'stock_adr20_pct':lambda t:bucket(number(t['adr20']),[2,3,5,8]),
        }
        for field,fn in fields.items():
            sections=defaultdict(list)
            for t in trades:sections[fn(t)].append(t)
            for label,group in sections.items():
                grouped.append({'strategy':strategy,'dimension':field,'bucket':label,**group_summary(group)})
    with (OUT/'entry_quality.csv').open('w',newline='',encoding='utf8') as f:
        w=csv.DictWriter(f,fieldnames=list(grouped[0]));w.writeheader();w.writerows(grouped)
    print('wrote',len(grouped),'strata')


if __name__=='__main__':main()

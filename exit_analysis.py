"""Counterfactual execution analysis. Writes only to data/forensics."""
import csv
import json
from copy import deepcopy
from pathlib import Path
import duckdb
from backtest import load_market, corporate_actions, simulate
from performance import summarize
from strategies import STRATEGIES

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'data'/'forensics'


def write(path,records):
    if not records:return
    with path.open('w',newline='',encoding='utf8') as f:
        fields=list(dict.fromkeys(k for row in records for k in row))
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(records)


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    cfg=json.loads((ROOT/'backtest_config.json').read_text())
    sc=json.loads((ROOT/'strategy_config.json').read_text())
    con=duckdb.connect(str(ROOT/'data'/'nifty500.duckdb'),read_only=True)
    bars,signals=load_market(con,sc,include_non_eq_bars=True)
    actions=corporate_actions(con);con.close()
    legacy={day:{s:r for s,r in names.items() if r.get('series')=='EQ'} for day,names in bars.items()}
    scenarios=[('preserved_logic',legacy,'legacy'),('sizing_fix_only',legacy,'prior_close'),
               ('series_fix_only',bars,'legacy'),('both_fixes',bars,'prior_close')]
    comparison=[];curves={}
    for label,market,mode in scenarios:
        trades,curve,open_pos=simulate(market,signals,actions,cfg,list(STRATEGIES),sizing_mode=mode)
        report=summarize(trades,curve,cfg['initial_capital'])
        comparison.append({'scenario':label,'open_at_end':len(open_pos),**report})
        curves[label]=curve
        if label=='both_fixes':
            write(OUT/'corrected_combined_trades.csv',trades)
            write(OUT/'corrected_combined_equity.csv',curve)
    write(OUT/'before_after.csv',comparison)
    bydate={label:{r['date']:r for r in curve} for label,curve in curves.items()}
    equity=[]
    for day in sorted(bydate['preserved_logic']):
        old=bydate['preserved_logic'][day];new=bydate['both_fixes'][day]
        equity.append({'date':day,'baseline_marked_equity':old['equity'],
            'baseline_missing_position_bars':old['missing_position_bars'],
            'sizing_fix_only_equity':bydate['sizing_fix_only'][day]['equity'],
            'series_fix_only_equity':bydate['series_fix_only'][day]['equity'],
            'corrected_marked_equity':new['equity'],
            'corrected_missing_position_bars':new['missing_position_bars'],
            'difference':new['equity']-old['equity']})
    write(OUT/'equity_before_after.csv',equity)
    # Fixed sensitivity grid. Each variant is reported in both research
    # periods; no winner is selected using the validation period.
    variants=[]
    for rr in (1.5,2.0,3.0):variants.append((f'rr_{rr}',{'risk_reward':rr}))
    for mult in (1.5,2.0,2.5):variants.append((f'atr_{mult}',{'atr_stop_multiplier':mult}))
    for hold in (10,20,30):variants.append((f'hold_{hold}',{'holding_period':hold}))
    variants += [('trailing_on',{'trailing_stop':True}),('trend_exit_off',{'trend_reversal_exit':False})]
    sensitivity=[]
    for label,changes in variants:
        setting=deepcopy(cfg);setting.update(changes)
        for period in ('in_sample','validation'):
            start,end=cfg['research_periods'][period]
            trades,curve,_=simulate(bars,signals,actions,setting,list(STRATEGIES),start,end,sizing_mode='prior_close')
            sensitivity.append({'variant':label,'period':period,**summarize(trades,curve,setting['initial_capital'])})
    write(OUT/'exit_sensitivity.csv',sensitivity)
    print(json.dumps(comparison,indent=2,default=str))


if __name__=='__main__':main()

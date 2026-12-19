"""Predeclared portfolio-management counterfactuals on research periods."""
import csv
import json
from pathlib import Path
import duckdb
from backtest import load_market, corporate_actions, simulate
from performance import summarize
from strategies import STRATEGIES

ROOT=Path(__file__).resolve().parent
SCENARIOS={
    'baseline_one_per_stock':{},
    'cooldown_5_sessions_after_stop':{'cooldown_after_stop_sessions':5},
    'minimum_reward_cost_5':{'min_reward_to_cost':5},
    'minimum_expected_ATR_move_3pct':{'min_expected_atr_move_pct':3},
    'maximum_8_entries_per_month':{'max_trades_per_month':8},
}


def main():
    cfg=json.loads((ROOT/'backtest_config.json').read_text())
    sc=json.loads((ROOT/'strategy_config.json').read_text())
    con=duckdb.connect(str(ROOT/'data'/'nifty500.duckdb'),read_only=True)
    bars,signals=load_market(con,sc);actions=corporate_actions(con);con.close()
    report=[]
    for period in ('in_sample','validation'):
        start,end=cfg['research_periods'][period]
        for name,management in SCENARIOS.items():
            trades,curve,_=simulate(bars,signals,actions,cfg,list(STRATEGIES),start,end,management=management)
            x=summarize(trades,curve,cfg['initial_capital'])
            report.append({'period':period,'scenario':name,'parameters':json.dumps(management),
                'closed_trades':x['total_trades'],'final_marked_equity':x['final_capital'],
                'profit_factor':x['profit_factor'],'win_rate':x['win_rate'],
                'missing_position_bars':x['missing_open_position_bars']})
    with (ROOT/'data'/'forensics'/'position_scenarios.csv').open('w',newline='',encoding='utf8') as f:
        w=csv.DictWriter(f,fieldnames=list(report[0]));w.writeheader();w.writerows(report)
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()

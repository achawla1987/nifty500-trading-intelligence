"""Daily-bar historical NIFTY 500 simulator using existing screen rules."""
import argparse
import csv
import json
from collections import defaultdict, deque
from copy import deepcopy
from datetime import date
from pathlib import Path
import duckdb
from execution import exit_decision, fill_entry, fill_exit
from portfolio import size_position
from performance import summarize, period_returns
from strategies import STRATEGIES, score

ROOT=Path(__file__).resolve().parent


def load_market(con, screen_cfg, include_non_eq_bars=True, advanced_cfg=None):
    """One chronological pass through existing prices and indicator files."""
    query="""SELECT i.*,p.open,p.high,p.low,p.close,p.volume,
      m.symbol IS NOT NULL AS eligible
      FROM indicator_history i JOIN latest_prices p
      ON i.symbol=p.symbol AND i.date=p.date AND p.series='EQ'
      LEFT JOIN membership m ON i.symbol=m.symbol AND m.valid_from<=i.date
        AND (m.valid_to IS NULL OR i.date<m.valid_to)
      ORDER BY i.symbol,i.date"""
    cur=con.execute(query); columns=[x[0] for x in cur.description]
    bars=defaultdict(dict); signals=defaultdict(list)
    if advanced_cfg is not None:
        from advanced_strategies import STRATEGIES as ADVANCED, Supertrend
    history=deque(maxlen=253 if advanced_cfg is not None else 30); old_symbol=None
    supertrend=None
    while batch:=cur.fetchmany(10000):
        for values in batch:
            row=dict(zip(columns,values)); symbol=row['symbol']; day=row['date']
            row['series']='EQ'
            if symbol!=old_symbol:
                history.clear();old_symbol=symbol
                if advanced_cfg is not None:supertrend=Supertrend()
            bars[day][symbol]=row
            history.append(row)
            bullish=(supertrend.step(row, advanced_cfg['supertrend_pullback']['supertrend_atr_multiplier'])
                     if advanced_cfg is not None else None)
            if not row['eligible'] or row['unresolved_action'] and screen_cfg.get('reject_unresolved_actions',True):
                continue
            rows=list(history)
            for name,rule in STRATEGIES.items():
                if not screen_cfg[name].get('enabled',True):continue
                decision=rule(rows,screen_cfg[name])
                if decision.status=='confirmed':
                    value,_=score(row,screen_cfg['scoring'])
                    signals[day].append((symbol,name,value,row['atr14']))
            if advanced_cfg is not None:
                for name,rule in ADVANCED.items():
                    if not advanced_cfg[name].get('enabled',True):continue
                    decision=(rule(rows,advanced_cfg[name],bullish) if name=='supertrend_pullback'
                              else rule(rows,advanced_cfg[name]))
                    if decision.status=='confirmed':
                        value,_=score(row,screen_cfg['scoring'])
                        signals[day].append((symbol,name,value,row['atr14']))
    if include_non_eq_bars:
        extras=con.execute("SELECT p.date,p.symbol,p.series,p.open,p.high,p.low,p.close,p.volume FROM latest_prices p WHERE p.series IN ('BE','BZ') AND p.symbol IN (SELECT DISTINCT symbol FROM membership) ORDER BY p.date,p.symbol").fetchall()
        for day,symbol,series,op,hi,lo,close,volume in extras:
            if symbol not in bars[day]:
                bars[day][symbol]=dict(date=day,symbol=symbol,series=series,open=op,high=hi,low=lo,close=close,volume=volume,ema20=None,atr14=None)
    return bars,signals


def corporate_actions(con):
    result=defaultdict(list)
    for symbol,day,kind,num,den,old,new in con.execute("SELECT symbol,ex_date,type,ratio_num,ratio_den,face_value_from,face_value_to FROM actions WHERE ex_date>=DATE '2020-01-01' AND type IN ('split','bonus','demerger','merger','rights')").fetchall():
        result[(day,symbol)].append((kind,num,den,old,new))
    return result


def simulate(bars, signals, actions, cfg, strategies, start=None, end=None, sizing_mode='prior_close', management=None):
    management=management or {}
    dates=[d for d in sorted(bars) if (start is None or str(d)>=start) and (end is None or str(d)<=end)]
    cash=float(cfg['initial_capital']); positions={}; trades=[]; curve=[]
    last_month=None; previous_day=None;last_stop={};entries_this_month=0
    for day_index,day in enumerate(dates):
        today=bars[day]; month=str(day)[:7]; contribution=0
        if last_month is not None and month!=last_month:
            contribution=float(cfg['monthly_contribution']);cash+=contribution
            entries_this_month=0
        last_month=month
        # Ex-date share adjustments precede the exchange bar. Unsupported
        # events are retained as explicit trade quality flags.
        for symbol,pos in list(positions.items()):
            for kind,num,den,old,new in actions.get((day,symbol),[]):
                factor=(new/old if kind=='split' and old and new and old>0 and new>0 else
                        den/(num+den) if kind=='bonus' and num and den and num>0 and den>0 else None)
                if factor is None:
                    pos['unresolved_action']=True
                else:
                    new_shares=pos['shares']/factor
                    if new_shares!=int(new_shares):pos['unresolved_action']=True
                    # Fractional entitlement proceeds are unknown. Omit the
                    # fraction conservatively and flag the affected trade.
                    pos['shares']=int(new_shares)
                    pos['stop']*=factor;pos['target']*=factor
        # At the current open, fill exits requested after a prior completed bar.
        for symbol,pos in list(positions.items()):
            bar=today.get(symbol)
            if bar is None:continue
            if pos.get('pending_exit'):
                price=bar['open']*(1-cfg['slippage_bps']/10000)
                cash+=fill_exit(price,pos['shares'],cfg)
                cost=pos['entry_total']; proceeds=fill_exit(price,pos['shares'],cfg)
                trades.append({**pos,'exit_date':str(day),'exit_price':price,'exit_reason':pos['pending_exit'],
                    'net_pnl':proceeds-cost,'return_pct':100*(proceeds/cost-1),'holding_sessions':pos['held']})
                del positions[symbol]
        if previous_day is not None:
            candidates=sorted((s for s in signals.get(previous_day,[]) if s[1] in strategies),key=lambda x:(-x[2],x[0],x[1]))
            for symbol,strategy,rank_score,atr in candidates:
                if symbol in positions or symbol not in today or len(positions)>=cfg['max_positions']:continue
                if management.get('max_trades_per_month') is not None and entries_this_month>=management['max_trades_per_month']:continue
                if management.get('cooldown_after_stop_sessions') and symbol in last_stop and day_index-last_stop[symbol]<=management['cooldown_after_stop_sessions']:continue
                bar=today[symbol]
                if bar['open'] is None or bar['open']<=0 or atr is None or atr<=0:continue
                expected_move_pct=100*cfg['atr_stop_multiplier']*cfg['risk_reward']*atr/bar['open']
                if expected_move_pct<management.get('min_expected_atr_move_pct',0):continue
                def open_mark(k,p):
                    if sizing_mode=='prior_close':
                        return p['entry_price'] if p['entry_date']==str(day) else p['last_close']
                    return today.get(k,{}).get('close',p['last_close'])
                equity=cash+sum(p['shares']*open_mark(k,p) for k,p in positions.items())
                exposure=sum(p['shares']*open_mark(k,p) for k,p in positions.items())
                strategy_exposure=sum(p['shares']*open_mark(k,p) for k,p in positions.items() if p['strategy']==strategy)
                shares=size_position(cash,equity,exposure,strategy_exposure,strategy,bar['open'],atr,cfg)
                if not shares:continue
                price,total=fill_entry(bar['open'],shares,cfg)
                if management.get('min_reward_to_cost'):
                    target=(price+cfg['risk_reward']*cfg['atr_stop_multiplier']*atr)*(1-cfg['slippage_bps']/10000)
                    buy_cost=total-price*shares
                    sell_cost=target*shares-fill_exit(target,shares,cfg)
                    gross_reward=(target-price)*shares
                    ratio=gross_reward/(buy_cost+sell_cost) if buy_cost+sell_cost>0 else float('inf')
                    if ratio<management['min_reward_to_cost']:continue
                cash-=total
                entries_this_month+=1
                distance=cfg['atr_stop_multiplier']*atr
                positions[symbol]=dict(symbol=symbol,strategy=strategy,signal_date=str(previous_day),entry_date=str(day),
                    entry_price=price,entry_total=total,shares=shares,stop=price-distance,
                    target=price+cfg['risk_reward']*distance,held=0,last_close=bar['close'],
                    unresolved_action=False,signal_score=rank_score,pending_exit=None)
        for symbol,pos in list(positions.items()):
            bar=today.get(symbol)
            if bar is None:continue
            if bar.get('series') in ('BE','BZ'):pos['series_transition']=True
            pos['held']+=1;pos['last_close']=bar['close']
            decision=exit_decision(pos,bar,cfg)
            if decision is not None:
                price,reason=decision
                if price is None:
                    pos['pending_exit']=reason
                else:
                    proceeds=fill_exit(price,pos['shares'],cfg)
                    cash+=proceeds;cost=pos['entry_total']
                    trades.append({**pos,'exit_date':str(day),'exit_price':price,'exit_reason':reason,
                        'net_pnl':proceeds-cost,'return_pct':100*(proceeds/cost-1),'holding_sessions':pos['held']})
                    if 'stop' in reason:last_stop[symbol]=day_index
                    del positions[symbol]
            if symbol in positions and cfg['trailing_stop'] and bar['close'] is not None:
                pos['stop']=max(pos['stop'],bar['close']-cfg['atr_stop_multiplier']*(bar['atr14'] or 0))
        missing_position_bars=sum(s not in today for s in positions)
        exposure=sum(p['shares']*today.get(s,{}).get('close',p['last_close']) for s,p in positions.items())
        curve.append(dict(date=str(day),cash=cash,equity=cash+exposure,exposure=exposure,
            open_positions=len(positions),contribution=contribution,missing_position_bars=missing_position_bars,
            valuation_verified=missing_position_bars==0))
        previous_day=day
    return trades,curve,positions


def write_csv(path,rows):
    if not rows:return
    with path.open('w',newline='',encoding='utf8') as handle:
        fields=list(dict.fromkeys(k for row in rows for k in row))
        writer=csv.DictWriter(handle,fieldnames=fields);writer.writeheader();writer.writerows(rows)


def main():
    args=argparse.ArgumentParser()
    args.add_argument('--config',type=Path,default=ROOT/'backtest_config.json')
    args.add_argument('--start');args.add_argument('--end')
    opts=args.parse_args()
    cfg=json.loads(opts.config.read_text());screen_cfg=json.loads((ROOT/'strategy_config.json').read_text())
    con=duckdb.connect(str(ROOT/'data'/'nifty500.duckdb'),read_only=True)
    bars,signals=load_market(con,screen_cfg);actions=corporate_actions(con);con.close()
    out=ROOT/'data'/'backtests_corrected';out.mkdir(parents=True,exist_ok=True)
    reports={}; variants={**{name:[name] for name in STRATEGIES},'combined':list(STRATEGIES)}
    for name,names in variants.items():
        setting=deepcopy(cfg)
        if name!='combined':setting['strategy_allocation']={name:1.0}
        trades,curve,open_pos=simulate(bars,signals,actions,setting,names,opts.start,opts.end)
        report=summarize(trades,curve,setting['initial_capital'])
        report['open_positions_at_end']=len(open_pos)
        reports[name]=report
        folder=out/name;folder.mkdir(exist_ok=True)
        write_csv(folder/'trades.csv',trades);write_csv(folder/'equity_curve.csv',curve)
        write_csv(folder/'open_positions.csv',[{'symbol':symbol,**position} for symbol,position in open_pos.items()])
        write_csv(folder/'monthly_returns.csv',period_returns(curve,'month'))
        write_csv(folder/'yearly_returns.csv',period_returns(curve,'year'))
        (folder/'summary.json').write_text(json.dumps(report,indent=2,default=str))
        print(name,report['total_trades'],report['final_capital'])
    write_csv(out/'comparison.csv',[{'strategy':k,**v} for k,v in reports.items()])
    # Predeclared periods are evaluated independently. The final holdout is
    # not consulted when defining rules or choosing sensitivity parameters.
    walk=[]
    for name,(start,end) in cfg['research_periods'].items():
        for strategy,names in variants.items():
            setting=deepcopy(cfg)
            if strategy!='combined':setting['strategy_allocation']={strategy:1.0}
            trades,curve,_=simulate(bars,signals,actions,setting,names,start,end)
            walk.append({'period':name,'strategy':strategy,**summarize(trades,curve,setting['initial_capital'])})
    write_csv(out/'period_comparison.csv',walk)
    # Expanding training windows and fixed, forward-only evaluation years.
    # No parameter selection reads an evaluation or holdout period.
    forward=[]
    windows=[('2020-2021','2022','2022-01-01','2022-12-31'),
             ('2020-2022','2023','2023-01-01','2023-12-31'),
             ('2020-2023','2024','2024-01-01','2024-12-31')]
    for train_label,test_label,start,end in windows:
        for strategy,names in variants.items():
            setting=deepcopy(cfg)
            if strategy!='combined':setting['strategy_allocation']={strategy:1.0}
            trades,curve,_=simulate(bars,signals,actions,setting,names,start,end)
            forward.append({'training_window':train_label,'evaluation_window':test_label,
                'strategy':strategy,**summarize(trades,curve,setting['initial_capital'])})
    write_csv(out/'walk_forward.csv',forward)
    sensitivity=[]
    for rr in cfg['risk_reward_sensitivity']:
        for name,names in variants.items():
            setting=deepcopy(cfg);setting['risk_reward']=rr
            if name!='combined':setting['strategy_allocation']={name:1.0}
            trades,curve,_=simulate(bars,signals,actions,setting,names,
                *cfg['research_periods']['in_sample'])
            sensitivity.append({'risk_reward':rr,'strategy':name,**summarize(trades,curve,setting['initial_capital'])})
    write_csv(out/'sensitivity_in_sample.csv',sensitivity)


if __name__=='__main__':main()

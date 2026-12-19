"""Trade and daily-equity performance summaries with no benchmark fabrication."""
from collections import defaultdict
from datetime import date
from math import sqrt


def summarize(trades, curve, initial):
    closed=[t for t in trades if t.get('exit_date')]
    pnl=[t['net_pnl'] for t in closed]
    returns=[t['return_pct'] for t in closed]
    wins=[x for x in pnl if x>0]; losses=[x for x in pnl if x<0]
    daily=[curve[i]['equity']/curve[i-1]['equity']-1 for i in range(1,len(curve)) if curve[i-1]['equity']>0]
    mean=sum(daily)/len(daily) if daily else None
    std=sqrt(sum((x-mean)**2 for x in daily)/len(daily)) if daily else None
    downside=sqrt(sum(min(x,0)**2 for x in daily)/len(daily)) if daily else None
    peak=0; max_dd=0
    for point in curve:
        peak=max(peak,point['equity'])
        if peak: max_dd=min(max_dd,point['equity']/peak-1)
    final=curve[-1]['equity'] if curve else initial
    years=(date.fromisoformat(str(curve[-1]['date']))-date.fromisoformat(str(curve[0]['date']))).days/365.25 if len(curve)>1 else 0
    contributed=initial+sum(x.get('contribution',0) for x in curve)
    # CAGR is undefined with additional contributions because simple endpoint
    # annualization would misattribute deposits to investment performance.
    return dict(total_trades=len(closed),winning_trades=len(wins),losing_trades=len(losses),
        win_rate=len(wins)/len(closed) if closed else None,
        average_win=sum(wins)/len(wins) if wins else None,
        average_loss=sum(losses)/len(losses) if losses else None,
        average_return_pct=sum(returns)/len(returns) if returns else None,
        average_holding_sessions=sum(t['holding_sessions'] for t in closed)/len(closed) if closed else None,
        largest_win=max(pnl) if pnl else None,largest_loss=min(pnl) if pnl else None,
        initial_capital=initial,contributed_capital=contributed,final_capital=final,
        net_profit_loss=final-contributed,total_return_pct=100*(final/contributed-1) if contributed else None,
        cagr=(final/initial)**(1/years)-1 if years and initial>0 and contributed==initial and final>0 else None,
        maximum_drawdown=max_dd,
        sharpe=mean/std*sqrt(252) if std and std>0 else None,
        sortino=mean/downside*sqrt(252) if downside and downside>0 else None,
        profit_factor=sum(wins)/abs(sum(losses)) if losses else None,
        expectancy=sum(pnl)/len(pnl) if pnl else None,
        exposure_pct=100*sum(x['exposure']/x['equity'] for x in curve if x['equity']>0)/len(curve) if curve else 0,
        missing_open_position_bars=sum(x.get('missing_position_bars',0) for x in curve),
        valuation_unverified_sessions=sum(x.get('missing_position_bars',0)>0 for x in curve),
        final_valuation_verified=not curve or curve[-1].get('missing_position_bars',0)==0,
        unresolved_action_trades=sum(bool(t.get('unresolved_action')) for t in closed),
        benchmark_return_pct=None,benchmark_drawdown=None,excess_return_pct=None)


def period_returns(curve, unit):
    groups=defaultdict(list)
    for row in curve:
        key=str(row['date'])[:7 if unit=='month' else 4]
        groups[key].append(row)
    out=[]; prior=None
    for key,points in sorted(groups.items()):
        start=prior if prior is not None else points[0]['equity']
        end=points[-1]['equity']
        # Deposit-neutral approximation based on period contributions.
        deposits=sum(x.get('contribution',0) for x in points)
        out.append({'period':key,'return_pct':100*((end-deposits)/start-1) if start>0 else None})
        prior=end
    return out

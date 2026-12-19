"""Phase 5.3 research runner. Writes only to data/advanced_backtests."""
import argparse
import csv
import json
from collections import Counter
from itertools import combinations
from copy import deepcopy
from pathlib import Path

import duckdb

from advanced_strategies import STRATEGIES as ADVANCED
from backtest import corporate_actions, load_market, simulate, write_csv
from performance import period_returns, summarize
from strategies import STRATEGIES as ORIGINAL

ROOT = Path(__file__).resolve().parent


def run_variant(bars, signals, actions, base, names, start=None, end=None, holding=None, reward=None, allocation=None):
    cfg = deepcopy(base)
    cfg['strategy_allocation'] = allocation if allocation is not None else ({name: 1 / len(names) for name in names} if names else {})
    if holding is not None: cfg['holding_period'] = holding
    if reward is not None: cfg['risk_reward'] = reward
    trades, curve, open_positions = simulate(bars, signals, actions, cfg, names, start, end)
    result = summarize(trades, curve, cfg['initial_capital'])
    months = period_returns(curve, 'month')
    active = len({t['entry_date'][:7] for t in trades})
    result['trades_per_active_month'] = len(trades) / active if active else None
    result['positive_month_fraction'] = sum(x['return_pct'] > 0 for x in months if x['return_pct'] is not None) / len(months) if months else None
    result['open_positions_at_end'] = len(open_positions)
    return result, trades, curve, months


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--start'); parser.add_argument('--end')
    args = parser.parse_args()
    base = json.loads((ROOT / 'backtest_config.json').read_text())
    screen = json.loads((ROOT / 'strategy_config.json').read_text())
    advanced = json.loads((ROOT / 'advanced_strategy_config.json').read_text())
    db = duckdb.connect(str(ROOT / 'data' / 'nifty500.duckdb'), read_only=True)
    try:
        bars, signals = load_market(db, screen, advanced_cfg=advanced)
        actions = corporate_actions(db)
    finally:
        db.close()
    out = ROOT / 'data' / 'advanced_backtests'; out.mkdir(parents=True, exist_ok=True)
    originals = list(ORIGINAL); new = list(ADVANCED)
    counts=Counter(); overlaps=Counter()
    for daily in signals.values():
        by_stock={}
        for symbol,name,_,_ in daily:
            counts[name]+=1
            by_stock.setdefault(symbol,set()).add(name)
        for names_on_stock in by_stock.values():
            overlaps.update(combinations(sorted(names_on_stock),2))
    write_csv(out / 'signal_overlap.csv', [{'strategy_a':a,'strategy_b':b,'same_stock_day_signals':n,
        'share_of_smaller_signal_set':n/min(counts[a],counts[b])} for (a,b),n in overlaps.items()])
    write_csv(out / 'signal_counts.csv', [{'strategy':name,'confirmed_signal_days':count} for name,count in counts.items()])
    variants = {**{name: [name] for name in originals + new},
                'original_combined': originals, 'advanced_combined': new,
                'all_available_combined': originals + new}
    comparison = []
    trade_rows = []
    monthly = []; yearly = []
    period_rows = []
    for label, names in variants.items():
        allocation = base['strategy_allocation'] if label == 'original_combined' else None
        report, trades, curve, months = run_variant(bars, signals, actions, base, names, args.start, args.end, allocation=allocation)
        comparison.append({'strategy': label, **report})
        trade_rows.extend({'variant': label, **t} for t in trades)
        monthly.extend({'strategy': label, **x} for x in months)
        yearly.extend({'strategy': label, **x} for x in period_returns(curve, 'year'))
        folder = out / label; folder.mkdir(exist_ok=True)
        write_csv(folder / 'trades.csv', trades)
        write_csv(folder / 'equity_curve.csv', curve)
        write_csv(folder / 'monthly_returns.csv', months)
        write_csv(folder / 'yearly_returns.csv', period_returns(curve, 'year'))
        (folder / 'summary.json').write_text(json.dumps(report, indent=2, default=str))
        print(label, report['total_trades'], round(report['total_return_pct'], 2), flush=True)
        for period, (start, end) in base['research_periods'].items():
            item, _, _, _ = run_variant(bars, signals, actions, base, names, start, end, allocation=allocation)
            period_rows.append({'period': period, 'strategy': label, **item})
    # Selection uses in-sample and 2024 validation only. Holdout metrics do not
    # affect membership of the robust portfolio.
    by_period = {(r['strategy'], r['period']): r for r in period_rows}
    selection = []
    for name in originals + new:
        train = by_period[name, 'in_sample']; valid = by_period[name, 'validation']
        passes = (train['total_trades'] >= advanced['research']['minimum_validation_trades']
                  and valid['total_trades'] >= advanced['research']['minimum_validation_trades']
                  and train['net_profit_loss'] > 0 and valid['net_profit_loss'] > 0
                  and (train['profit_factor'] or 0) > 1 and (valid['profit_factor'] or 0) > 1
                  and valid['maximum_drawdown'] >= -advanced['research']['maximum_validation_drawdown'])
        selection.append({'strategy': name, 'selected': passes,
                          'training_trades': train['total_trades'], 'validation_trades': valid['total_trades'],
                          'training_net': train['net_profit_loss'], 'validation_net': valid['net_profit_loss']})
    selected = [x['strategy'] for x in selection if x['selected']]
    if selected:
        report, trades, curve, months = run_variant(bars, signals, actions, base, selected, args.start, args.end)
        comparison.append({'strategy': 'validation_selected_combined', **report})
        trade_rows.extend({'variant': 'validation_selected_combined', **t} for t in trades)
        monthly.extend({'strategy': 'validation_selected_combined', **x} for x in months)
        yearly.extend({'strategy': 'validation_selected_combined', **x} for x in period_returns(curve, 'year'))
        folder = out / 'validation_selected_combined'; folder.mkdir(exist_ok=True)
        write_csv(folder / 'trades.csv', trades); write_csv(folder / 'equity_curve.csv', curve)
        (folder / 'summary.json').write_text(json.dumps(report, indent=2, default=str))
    forward = []
    for train, label, start, end in [('2020-2021','2022','2022-01-01','2022-12-31'),
                                      ('2020-2022','2023','2023-01-01','2023-12-31'),
                                      ('2020-2023','2024','2024-01-01','2024-12-31')]:
        for name in new:
            report, _, _, _ = run_variant(bars, signals, actions, base, [name], start, end)
            forward.append({'training_window': train, 'evaluation_window': label, 'strategy': name, **report})
    sensitivity = []
    start, end = base['research_periods']['in_sample']
    for name in new:
        for hold in advanced['research']['holding_period_sensitivity']:
            report, _, _, _ = run_variant(bars, signals, actions, base, [name], start, end, holding=hold)
            sensitivity.append({'strategy': name, 'parameter': 'holding_period', 'value': hold, **report})
        for reward in advanced['research']['risk_reward_sensitivity']:
            report, _, _, _ = run_variant(bars, signals, actions, base, [name], start, end, reward=reward)
            sensitivity.append({'strategy': name, 'parameter': 'risk_reward', 'value': reward, **report})
    write_csv(out / 'strategy_comparison.csv', comparison)
    write_csv(out / 'trade_level.csv', trade_rows)
    write_csv(out / 'monthly_performance.csv', monthly)
    write_csv(out / 'yearly_performance.csv', yearly)
    write_csv(out / 'period_comparison.csv', period_rows)
    write_csv(out / 'walk_forward.csv', forward)
    write_csv(out / 'parameter_sensitivity_in_sample.csv', sensitivity)
    write_csv(out / 'selection.csv', selection)
    (out / 'run_metadata.json').write_text(json.dumps({'source_database': str(ROOT / 'data' / 'nifty500.duckdb'),
        'latest_session': str(max(bars)), 'strategy_f': 'pending: verified NIFTY 50 benchmark missing',
        'selected_strategies': selected, 'baseline_holding_period': base['holding_period'],
        'execution': 'next-session open, existing corrected simulator and unchanged costs'}, indent=2))


if __name__ == '__main__': main()

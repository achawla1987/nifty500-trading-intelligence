"""Pure screening rules over completed price and stored indicator rows."""
from dataclasses import dataclass


@dataclass
class Decision:
    strategy: str
    status: str
    reasons: list[str]
    setup_date: str | None = None
    confirmation_date: str | None = None


def common(row, previous):
    reasons = []
    if row['ema20'] is None or row['ema50'] is None:
        reasons.append('EMA warm-up incomplete')
    elif not (row['close'] > row['ema20'] > row['ema50']):
        reasons.append('price/EMA20/EMA50 trend condition failed')
    if previous is None:
        reasons.append('no previous bar')
    return reasons


def nr_breakout(rows, cfg):
    row = rows[-1]
    reasons = common(row, rows[-2] if len(rows)>1 else None)
    if len(rows) < cfg['lookback'] + 1:
        reasons.append('insufficient consolidation history')
        return Decision('nr_breakout','rejected',reasons)
    prior = rows[:-1]
    setups = [r for r in prior[-cfg['setup_max_age']:] if r['nr4'] or r['nr7']]
    if not setups and not (row['nr4'] or row['nr7']):
        reasons.append('no recent NR4/NR7 contraction')
        return Decision('nr_breakout','rejected',reasons)
    pivot = max(r['high'] for r in prior[-cfg['lookback']:])
    setup = setups[-1] if setups else row
    if setups and row['close'] > pivot:
        if row['relative_volume'] is None or row['relative_volume'] < cfg['relative_volume_min']:
            reasons.append('breakout lacks relative volume')
        if not reasons:
            return Decision('nr_breakout','confirmed',[f'close {row["close"]:.2f} above prior high {pivot:.2f}', 'volume confirmed'],str(setup['date']),str(row['date']))
    else:
        if setups:
            reasons.append('close has not broken prior consolidation high')
        if row['close'] < pivot * (1-cfg['setup_proximity_pct']/100):
            reasons.append('setup is too far below pivot')
        if not common(row, rows[-2]) and row['close'] >= pivot * (1-cfg['setup_proximity_pct']/100):
            return Decision('nr_breakout','setup',[f'NR contraction, pivot {pivot:.2f}']+reasons,str(setup['date']))
    return Decision('nr_breakout','rejected',reasons or ['breakout conditions incomplete'],str(setup['date']))


def rsi_momentum(rows, cfg):
    row = rows[-1]
    previous = rows[-2] if len(rows)>1 else None
    reasons = common(row, previous)
    rsi = row['rsi14']
    if rsi is None or not cfg['rsi_min'] <= rsi <= cfg['rsi_max']:
        reasons.append('RSI outside configured range or unavailable')
    if previous and row['close'] <= previous['close'] * (1+cfg['daily_return_min_pct']/100):
        reasons.append('daily price momentum below threshold')
    if row['relative_volume'] is None or row['relative_volume'] < cfg['relative_volume_min']:
        reasons.append('relative volume below threshold or unavailable')
    return Decision('rsi_momentum','confirmed' if not reasons else 'rejected',reasons or ['RSI, trend, price and volume confirmed'],confirmation_date=str(row['date']) if not reasons else None)


def adr_expansion(rows, cfg):
    row = rows[-1]
    previous = rows[-2] if len(rows)>1 else None
    reasons = common(row, previous)
    if not previous or previous['adr5'] is None or previous['adr20'] is None or previous['adr20']<=0 or previous['adr5'] > cfg['adr_contraction_ratio']*previous['adr20']:
        reasons.append('prior ADR contraction absent')
    if previous and (previous['high']-previous['low'])>0:
        expanded = (row['high']-row['low']) >= cfg['range_expansion_ratio']*(previous['high']-previous['low'])
    else:
        expanded = False
    if not expanded:
        reasons.append('daily range has not expanded')
    if row['relative_volume'] is None or row['relative_volume'] < cfg['relative_volume_min']:
        reasons.append('relative volume below threshold or unavailable')
    if not reasons:
        return Decision('adr_expansion','confirmed',['prior ADR contraction followed by range and volume expansion'],str(previous['date']),str(row['date']))
    if len(reasons)==2 and 'daily range has not expanded' in reasons and 'relative volume below threshold or unavailable' in reasons:
        return Decision('adr_expansion','setup',['prior ADR contraction; awaiting range and volume expansion'],str(previous['date']))
    return Decision('adr_expansion','rejected',reasons)


STRATEGIES = {'nr_breakout':nr_breakout,'rsi_momentum':rsi_momentum,'adr_expansion':adr_expansion}


def score(row, weights):
    """Fixed-denominator score. Missing components contribute zero and are listed."""
    missing = []
    parts = {}
    if row['ema20'] and row['ema50']:
        parts['trend'] = max(0,min(1,0.5+(row['close']/row['ema20']-1)*5+(row['ema20']/row['ema50']-1)*5))
    if row['rsi14'] is not None:
        parts['momentum'] = max(0,min(1,(row['rsi14']-40)/30))
    if row['nr4'] is not None and row['adr5'] is not None and row['adr20'] is not None and row['adr20']>0:
        parts['volatility'] = max(float(bool(row['nr4'] or row['nr7'])),max(0,min(1,1-row['adr5']/row['adr20'])))
    if row['relative_volume'] is not None:
        parts['volume'] = max(0,min(1,row['relative_volume']/2))
    if row['delivery_trend'] is not None:
        parts['delivery'] = max(0,min(1,0.5+row['delivery_trend']/10))
    for key in weights:
        if key not in parts: missing.append(key)
    return round(100*sum(parts.get(k,0)*v for k,v in weights.items())/sum(weights.values()),2), missing

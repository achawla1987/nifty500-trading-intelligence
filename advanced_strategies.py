"""Causal rules over existing completed bars and stored indicators."""
from strategies import Decision


class Supertrend:
    """Incremental final-band calculation; ATR is supplied by indicator_history."""
    def __init__(self):
        self.upper = self.lower = self.previous_close = None
        self.bullish = None

    def step(self, row, multiplier):
        atr = row.get('atr14')
        if atr is None or atr <= 0 or row.get('high') is None or row.get('low') is None or row.get('close') is None:
            self.upper = self.lower = self.previous_close = self.bullish = None
            return None
        mid = (row['high'] + row['low']) / 2
        basic_upper, basic_lower = mid + multiplier * atr, mid - multiplier * atr
        old_upper, old_lower, old_close = self.upper, self.lower, self.previous_close
        self.upper = basic_upper if old_upper is None or old_close is None or basic_upper < old_upper or old_close > old_upper else old_upper
        self.lower = basic_lower if old_lower is None or old_close is None or basic_lower > old_lower or old_close < old_lower else old_lower
        if self.bullish is None:
            self.bullish = row['close'] >= mid
        elif self.bullish and old_lower is not None and row['close'] < old_lower:
            self.bullish = False
        elif not self.bullish and old_upper is not None and row['close'] > old_upper:
            self.bullish = True
        self.previous_close = row['close']
        return self.bullish


def _reject(name, reasons):
    return Decision(name, 'rejected', reasons)


def trend_breakout(rows, cfg):
    name = 'trend_breakout'
    if len(rows) < max(cfg['resistance_lookback'] + 1, cfg['setup_max_age'] + 1):
        return _reject(name, ['insufficient history'])
    r = rows[-1]; prior = rows[:-1]
    if any(r.get(k) is None for k in ('ema20', 'ema50', 'close', 'relative_volume')):
        return _reject(name, ['missing trend, price or volume'])
    if not (r['close'] > r['ema20'] > r['ema50']):
        return _reject(name, ['trend filter failed'])
    setups = [x for x in prior[-cfg['setup_max_age']:] if x.get('nr4') or x.get('nr7')]
    if not setups:
        return _reject(name, ['no prior NR4/NR7 setup'])
    pivot = max(x['high'] for x in prior[-cfg['resistance_lookback']:])
    if cfg['delivery_pct_min'] is not None and (r.get('delivery_pct') is None or r['delivery_pct'] < cfg['delivery_pct_min']):
        return _reject(name, ['delivery confirmation unavailable or low'])
    if r['close'] > pivot and r['relative_volume'] >= cfg['relative_volume_min']:
        return Decision(name, 'confirmed', [f'close above prior {cfg["resistance_lookback"]}-session high {pivot:.2f}', 'NR and volume confirmed'], str(setups[-1]['date']), str(r['date']))
    if r['close'] >= pivot * (1 - cfg['setup_proximity_pct']/100):
        return Decision(name, 'setup', [f'near prior resistance {pivot:.2f}; breakout unconfirmed'], str(setups[-1]['date']))
    return _reject(name, ['below setup proximity'])


def supertrend_pullback(rows, cfg, bullish):
    name = 'supertrend_pullback'
    if len(rows) < 2:
        return _reject(name, ['insufficient history'])
    r, p = rows[-1], rows[-2]
    required = ('ema20', 'ema50', 'rsi14', 'relative_volume', 'close', 'open')
    if any(r.get(k) is None for k in required) or p.get('close') is None or p.get('high') is None or p.get('ema20') is None or p.get('ema50') is None:
        return _reject(name, ['missing indicator or price'])
    if bullish is not True or not (r['ema20'] > r['ema50'] and r['close'] > r['ema20']):
        return _reject(name, ['bullish trend unavailable'])
    near = min(abs(p['close']/p['ema20']-1), abs(p['close']/p['ema50']-1)) * 100
    if near > cfg['pullback_proximity_pct']:
        return _reject(name, ['no prior EMA pullback'])
    if r['close']/r['ema20']-1 > cfg['max_ema20_extension_pct']/100:
        return _reject(name, ['price extended from EMA20'])
    if not cfg['rsi_min'] <= r['rsi14'] <= cfg['rsi_max']:
        return _reject(name, ['RSI outside range'])
    if r['close'] > p['high'] and r['close'] > r['open'] and r['relative_volume'] >= cfg['relative_volume_min']:
        return Decision(name, 'confirmed', ['bullish Supertrend, EMA pullback and reversal confirmed'], str(p['date']), str(r['date']))
    return Decision(name, 'setup', ['EMA pullback; reversal or volume unconfirmed'], str(p['date']))


def high52_breakout(rows, cfg):
    name = 'high52_breakout'
    lookback = cfg['high_lookback_sessions']
    if len(rows) < lookback + 1:
        return _reject(name, ['52-week warm-up incomplete'])
    r = rows[-1]; prior = rows[-lookback-1:-1]
    required = ('ema20', 'ema50', 'ema200', 'rsi14', 'relative_volume', 'close')
    if any(r.get(k) is None for k in required) or any(x.get('high') is None for x in prior):
        return _reject(name, ['missing indicator or prior high'])
    if not (r['close'] > r['ema20'] > r['ema50'] > r['ema200']):
        return _reject(name, ['EMA alignment failed'])
    if r['close']/r['ema20']-1 > cfg['max_ema20_extension_pct']/100:
        return _reject(name, ['price extended from EMA20'])
    if r['rsi14'] < cfg['rsi_min']:
        return _reject(name, ['momentum below threshold'])
    if cfg['delivery_pct_min'] is not None and (r.get('delivery_pct') is None or r['delivery_pct'] < cfg['delivery_pct_min']):
        return _reject(name, ['delivery confirmation unavailable or low'])
    high = max(x['high'] for x in prior)
    if r['close'] > high and r['relative_volume'] >= cfg['relative_volume_min']:
        return Decision(name, 'confirmed', [f'close above prior 252-session high {high:.2f}', 'volume confirmed'], str(prior[-1]['date']), str(r['date']))
    if r['close'] >= high * (1 - cfg['setup_proximity_pct']/100):
        return Decision(name, 'setup', [f'near prior 252-session high {high:.2f}; breakout unconfirmed'], str(r['date']))
    return _reject(name, ['below high proximity'])


STRATEGIES = {'trend_breakout': trend_breakout, 'supertrend_pullback': supertrend_pullback, 'high52_breakout': high52_breakout}

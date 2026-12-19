"""Daily bar execution with conservative ambiguous-stop handling."""
from cost_model import trade_cost


def fill_entry(open_price, shares, cfg):
    price = open_price * (1 + cfg['slippage_bps']/10000)
    gross = price * shares
    return price, gross + trade_cost(gross, 'buy', cfg['costs'])


def exit_decision(position, bar, cfg):
    """Return (fill price, reason) or None. Intraday stop precedes target."""
    op, high, low, close = bar['open'],bar['high'],bar['low'],bar['close']
    stop, target = position['stop'],position['target']
    slip = 1-cfg['slippage_bps']/10000
    if op <= stop:
        return op*slip, 'stop_gap'
    if low <= stop:
        return stop*slip, 'ambiguous_stop_first' if high >= target else 'stop'
    if op >= target:
        return op*slip, 'target_gap'
    if high >= target:
        return target*slip, 'target'
    if cfg['trend_reversal_exit'] and bar.get('ema20') is not None and close < bar['ema20']:
        return None, 'trend_reversal_next_open'
    if position['held'] >= cfg['holding_period']:
        return None, 'max_holding_next_open'
    return None


def fill_exit(price, shares, cfg):
    gross = price*shares
    return gross-trade_cost(gross,'sell',cfg['costs'])

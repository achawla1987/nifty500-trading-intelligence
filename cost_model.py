"""Configurable equity charges. Legacy calls retain delivery treatment."""
def trade_cost(notional, side, cfg, product='delivery'):
    if product == 'intraday':
        if 'intraday' not in cfg:
            raise ValueError('An explicit intraday broker schedule is required')
        cfg = cfg['intraday']
    elif product != 'delivery':
        raise ValueError('Unknown product')
    brokerage = min(cfg['brokerage_cap_per_order'], notional * cfg['brokerage_bps'] / 10000)
    exchange = notional * cfg['exchange_bps'] / 10000
    sebi = notional * cfg['sebi_bps'] / 10000
    stt = notional * cfg[f'stt_{side}_bps'] / 10000
    stamp = notional * cfg['stamp_buy_bps'] / 10000 if side == 'buy' else 0
    dp = cfg['dp_sell_flat'] if side == 'sell' else 0
    gst = cfg['gst_rate'] * (brokerage + exchange + sebi + dp)
    return brokerage + exchange + sebi + stt + stamp + dp + gst

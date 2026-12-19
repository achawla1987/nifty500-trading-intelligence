"""Cash portfolio position sizing and allocation."""
from execution import fill_entry


def size_position(cash, equity, exposure, strategy_exposure, strategy, entry_open, atr, cfg):
    if atr is None or atr <= 0 or entry_open <= 0:
        return 0
    price = entry_open*(1+cfg['slippage_bps']/10000)
    risk_distance = cfg['atr_stop_multiplier']*atr
    if risk_distance <= 0 or price <= risk_distance:
        return 0
    risk_shares = int(equity*cfg['risk_per_trade']/risk_distance)
    remaining_total = max(0,equity*cfg['max_exposure']-exposure)
    allocation = cfg['strategy_allocation'].get(strategy,0)
    remaining_strategy = max(0,equity*cfg['max_exposure']*allocation-strategy_exposure)
    cap_shares = int(min(cash,remaining_total,remaining_strategy)/price)
    shares = max(0,min(risk_shares,cap_shares))
    while shares and fill_entry(entry_open,shares,cfg)[1]>cash:
        shares -= 1
    return shares

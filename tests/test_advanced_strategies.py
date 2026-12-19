from datetime import date, timedelta
import unittest

from advanced_strategies import Supertrend, high52_breakout, supertrend_pullback, trend_breakout


def row(n, close=100, high=101, low=99):
    return {'date': date(2020, 1, 1) + timedelta(days=n), 'open': close-1,
            'high': high, 'low': low, 'close': close, 'ema20': 95, 'ema50': 90,
            'ema200': 80, 'rsi14': 60, 'atr14': 2, 'relative_volume': 2,
            'delivery_pct': None, 'nr4': False, 'nr7': False}


def test_supertrend_uses_previous_band_and_changes_on_cross():
    trend = Supertrend()
    assert trend.step(row(0, close=100), 3) is True
    assert trend.step(row(1, close=90, high=91, low=89), 3) is False
    assert trend.step(row(2, close=110, high=111, low=109), 3) is True


def test_trend_breakout_requires_prior_setup_and_prior_resistance():
    rows = [row(i) for i in range(12)]
    rows[-2]['nr4'] = True
    rows[-1]['close'] = 103
    cfg = {'resistance_lookback': 10, 'setup_max_age': 3, 'setup_proximity_pct': 3,
           'relative_volume_min': 1.5, 'delivery_pct_min': None}
    assert trend_breakout(rows, cfg).status == 'confirmed'
    rows[-2]['nr4'] = False
    assert trend_breakout(rows, cfg).status == 'rejected'


def test_pullback_requires_previous_bar_and_reversal():
    previous = row(0, close=96, high=98)
    current = row(1, close=100, high=101)
    cfg = {'pullback_proximity_pct': 3, 'max_ema20_extension_pct': 8,
           'rsi_min': 50, 'rsi_max': 75, 'relative_volume_min': 1.2}
    assert supertrend_pullback([previous, current], cfg, True).status == 'confirmed'
    assert supertrend_pullback([previous, current], cfg, False).status == 'rejected'
    current['relative_volume'] = None
    assert supertrend_pullback([previous, current], cfg, True).status == 'rejected'


def test_52_week_high_excludes_current_bar_and_requires_warmup():
    rows = [row(i) for i in range(253)]
    rows[-1]['close'] = 103
    rows[-1]['high'] = 110
    cfg = {'high_lookback_sessions': 252, 'setup_proximity_pct': 5,
           'max_ema20_extension_pct': 12, 'rsi_min': 55,
           'relative_volume_min': 1.2, 'delivery_pct_min': None}
    assert high52_breakout(rows, cfg).status == 'confirmed'
    assert high52_breakout(rows[:-1], cfg).status == 'rejected'
    rows[-2]['high'] = 105
    assert high52_breakout(rows, cfg).status == 'setup'


class AdvancedStrategyTests(unittest.TestCase):
    def test_supertrend(self): test_supertrend_uses_previous_band_and_changes_on_cross()
    def test_trend_breakout(self): test_trend_breakout_requires_prior_setup_and_prior_resistance()
    def test_pullback(self): test_pullback_requires_previous_bar_and_reversal()
    def test_high52(self): test_52_week_high_excludes_current_bar_and_requires_warmup()

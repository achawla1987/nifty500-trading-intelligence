"""Independent arithmetic oracles for existing indicator formulas and action basis.

These pure-Python fixtures do not represent verified market evidence. NR calendar
semantics are tested separately through exchange_sessions; engines are not wired yet.
"""

import unittest
from datetime import date, timedelta

from indicators import calculate


def rows(closes, *, volume=None, delivery=None, span=2.0):
    first = date(2025, 1, 1)
    result = []
    for i, close in enumerate(closes):
        value = float(close)
        result.append((first + timedelta(days=i), value, value + span / 2,
                       value - span / 2, value,
                       volume[i] if volume is not None else 100.0,
                       delivery[i] if delivery is not None else 40.0))
    return result


def ema_reference(values, period):
    if len(values) < period:
        return None
    current = sum(values[:period]) / period
    for value in values[period:]:
        current += 2 / (period + 1) * (value - current)
    return current


def rsi_reference(values):
    changes = [b - a for a, b in zip(values, values[1:])]
    if len(changes) < 14:
        return None
    gain = sum(max(x, 0) for x in changes[:14]) / 14
    loss = sum(max(-x, 0) for x in changes[:14]) / 14
    for change in changes[14:]:
        gain = (13 * gain + max(change, 0)) / 14
        loss = (13 * loss + max(-change, 0)) / 14
    return 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)


def atr_reference(bars):
    tr = [max(hi - lo, abs(hi - bars[i - 1][4]), abs(lo - bars[i - 1][4]))
          for i, (_, _, hi, lo, _, _, _) in enumerate(bars) if i > 0]
    if len(tr) < 14:
        return None
    value = sum(tr[:14]) / 14
    for item in tr[14:]:
        value = (13 * value + item) / 14
    return value


def nr_reference(bars, count):
    if len(bars) < count:
        return None
    ranges = [bar[2] - bar[3] for bar in bars[-count:]]
    return ranges[-1] <= min(ranges)


class IndependentIndicatorArithmeticTests(unittest.TestCase):
    def test_ema20_50_200_seed_and_update(self):
        closes = [100 + i * 0.7 + (i % 5) * 0.3 for i in range(220)]
        actual = list(calculate(rows(closes)))
        for period in (20, 50, 200):
            key = f"ema{period}"
            self.assertIsNone(actual[period - 2][key])
            self.assertAlmostEqual(actual[period - 1][key], sum(closes[:period]) / period)
            self.assertAlmostEqual(actual[-1][key], ema_reference(closes, period))

    def test_wilder_rsi14_and_atr14(self):
        closes = [100 + (i // 3) * 0.8 + (i % 4 - 2) * 1.7 for i in range(50)]
        sample = rows(closes, span=3.0)
        actual = list(calculate(sample))
        self.assertIsNone(actual[13]["rsi14"])
        self.assertAlmostEqual(actual[-1]["rsi14"], rsi_reference(closes))
        self.assertAlmostEqual(actual[-1]["atr14"], atr_reference(sample))

    def test_nr4_nr7_ties_and_exact_ranges(self):
        sample = rows([100] * 7, span=4.0)
        sample[-1] = (sample[-1][0], 100, 101, 99, 100, 100, 40)
        actual = list(calculate(sample))
        self.assertEqual(actual[-1]["nr4"], nr_reference(sample, 4))
        self.assertEqual(actual[-1]["nr7"], nr_reference(sample, 7))
        tied = rows([100] * 7, span=4.0)
        self.assertTrue(list(calculate(tied))[-1]["nr4"])
        self.assertTrue(list(calculate(tied))[-1]["nr7"])

    def test_relative_volume_and_delivery_trend(self):
        volumes = [100.0] * 20 + [200.0]
        deliveries = [40.0] * 20 + [60.0]
        actual = list(calculate(rows([100] * 21, volume=volumes, delivery=deliveries)))[-1]
        self.assertAlmostEqual(actual["relative_volume"], volumes[-1] / (sum(volumes[:20]) / 20))
        self.assertAlmostEqual(actual["delivery_trend"], deliveries[-1] - sum(deliveries[:20]) / 20)
        deliveries[-1] = None
        self.assertIsNone(list(calculate(rows([100] * 21, volume=volumes, delivery=deliveries)))[-1]["delivery_trend"])

    def test_split_bonus_avoid_artificial_atr_and_false_nr(self):
        sample = rows([100] * 20, volume=[100] * 20, span=4.0)
        day = sample[-1][0] + timedelta(days=1)
        sample.append((day, 50, 51.5, 48.5, 50, 200, 40))
        split = (day, "split", None, None, 10, 5)
        bonus = (day, "bonus", 1, 1, None, None)
        without = list(calculate(sample))[-1]
        with_split = list(calculate(sample, (split,)))[-1]
        with_bonus = list(calculate(sample, (bonus,)))[-1]
        for corrected in (with_split, with_bonus):
            self.assertAlmostEqual(corrected["ema20"], 50.0)
            self.assertAlmostEqual(corrected["atr14"], 2 + (3 - 2) / 14)
            self.assertFalse(corrected["nr4"])
            self.assertFalse(corrected["nr7"])
            self.assertAlmostEqual(corrected["relative_volume"], 1.0)
        self.assertGreater(without["atr14"], 5.0)
        self.assertTrue(without["nr4"])
        self.assertTrue(without["nr7"])


if __name__ == "__main__":
    unittest.main()

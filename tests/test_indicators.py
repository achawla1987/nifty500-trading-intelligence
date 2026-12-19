import unittest
from datetime import date, timedelta
from math import isclose
from indicators import calculate


def bars(n=230, close=lambda i: 100+i, volume=lambda i: 100):
    return [(date(2020,1,1)+timedelta(days=i), close(i)-1, close(i)+1,
             close(i)-2, close(i), volume(i), 40+i/100) for i in range(n)]


class IndicatorTests(unittest.TestCase):
    def test_warmup_and_ema(self):
        result = list(calculate(bars()))
        self.assertIsNone(result[18]['ema20'])
        self.assertAlmostEqual(result[19]['ema20'], 109.5)
        self.assertIsNone(result[198]['ema200'])
        self.assertAlmostEqual(result[199]['ema200'], 199.5)

    def test_rsi_atr_adr(self):
        result = list(calculate(bars()))
        self.assertIsNone(result[13]['rsi14'])
        self.assertEqual(result[14]['rsi14'], 100)
        self.assertAlmostEqual(result[14]['atr14'], 3)
        self.assertIsNone(result[3]['adr5'])
        self.assertAlmostEqual(result[4]['adr5'], sum(300/(98+i) for i in range(5))/5)

    def test_nr_and_volume_delivery(self):
        data = bars(22, close=lambda i: 100, volume=lambda i: 200 if i==20 else 100)
        data[3] = (data[3][0], 100, 100.5, 99.5, 100, 100, 40)
        result = list(calculate(data))
        self.assertTrue(result[3]['nr4'])
        self.assertIsNone(result[5]['nr7'])
        self.assertTrue(result[20]['volume_expansion'])
        self.assertEqual(result[20]['relative_volume'], 2)
        self.assertAlmostEqual(result[20]['delivery_trend'], 0.1065)
        self.assertIsNotNone(result[19]['bb_width'])

    def test_missing_delivery_and_no_future_leakage(self):
        data = bars(30)
        data[20] = (*data[20][:6], None)
        short = list(calculate(data[:21]))
        future = list(calculate(data + bars(2, close=lambda i: 9999)))
        self.assertEqual(short[20]['ema20'], future[20]['ema20'])
        self.assertIsNone(short[20]['delivery_pct'])
        self.assertIsNone(short[20]['delivery_trend'])

    def test_invalid_bar_resets_warmup_and_squeeze_uses_past(self):
        data = bars(60, close=lambda i: 100 + (i % 7))
        result = list(calculate(data))
        self.assertIsNone(result[38]['bb_squeeze'])
        self.assertIsNotNone(result[39]['bb_squeeze'])
        data[45] = (data[45][0], 100, 99, 101, 100, 100, 40)
        reset = list(calculate(data))
        self.assertEqual(len(reset), 59)
        self.assertIsNone(reset[45]['ema20'])

    def test_split_and_bonus(self):
        data = bars(25, close=lambda i: 100, volume=lambda i: 100)
        split_day = data[20][0]
        data[20] = (split_day, 49, 51, 48, 50, 200, 40)
        actions = [(split_day,'split',None,None,10,5)]
        result = list(calculate(data,actions))
        self.assertAlmostEqual(result[20]['ema20'], 50)
        self.assertAlmostEqual(result[20]['relative_volume'], 1)
        self.assertFalse(result[20]['unresolved_action'])
        bonus = [(split_day,'bonus',1,1,None,None)]
        self.assertAlmostEqual(list(calculate(data,bonus))[20]['ema20'], 50)
        bad = [(split_day,'demerger',None,None,None,None)]
        self.assertTrue(list(calculate(data,bad))[20]['unresolved_action'])


if __name__ == '__main__':
    unittest.main()

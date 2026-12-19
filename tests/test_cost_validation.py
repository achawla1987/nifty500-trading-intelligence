import json
import unittest
from datetime import date,timedelta
from decimal import Decimal
from pathlib import Path
from cost_model import trade_cost
from cost_validation import expected_charge,break_even_sell_trigger,cost
from backtest import simulate

CFG=json.loads((Path(__file__).resolve().parents[1]/'backtest_config.json').read_text())


class CostValidationTests(unittest.TestCase):
    def test_independent_delivery_charge_example(self):
        c=CFG['costs'];gross=Decimal('10000')
        buy=expected_charge(gross,'buy',c)
        self.assertEqual(buy['brokerage'],Decimal('20'))
        self.assertEqual(buy['stt'],Decimal('10'))
        self.assertEqual(buy['stamp'],Decimal('1.5'))
        self.assertEqual(buy['dp'],Decimal('0'))
        self.assertEqual(sum(buy.values()),Decimal('35.46226'))
        sell=expected_charge(gross,'sell',c)
        self.assertEqual(sell['stamp'],Decimal('0'))
        self.assertEqual(sell['dp'],Decimal('12.5'))
        self.assertEqual(sum(sell.values()),Decimal('48.71226'))
        self.assertAlmostEqual(float(sum(buy.values())),trade_cost(10000,'buy',c))
        self.assertAlmostEqual(float(sum(sell.values())),trade_cost(10000,'sell',c))

    def test_break_even_price_recovers_cash_debit(self):
        c=CFG['costs'];shares=Decimal(10);entry=Decimal(100)
        debit=entry*shares+cost(entry*shares,'buy',c)
        slip=Decimal('0.0005')
        trigger=break_even_sell_trigger(debit,shares,slip,c)
        sale=trigger*(1-slip)*shares
        self.assertAlmostEqual(float(sale-cost(sale,'sell',c)),float(debit),places=8)

    def test_intraday_requires_explicit_profile(self):
        from cost_model import trade_cost
        with self.assertRaises(ValueError):trade_cost(10000,'buy',CFG['costs'],product='intraday')
        profile=json.loads((Path(__file__).resolve().parents[1]/'broker_cost_profiles.json').read_text())['fyers_current_reference']
        c={**CFG['costs'],'intraday':profile['intraday']}
        self.assertLess(trade_cost(10000,'sell',c,product='intraday'),trade_cost(10000,'sell',c))

    def test_monthly_cap_reduces_entries(self):
        dates=[date(2020,1,1)+timedelta(days=i) for i in range(3)]
        bar=lambda:dict(open=100,high=101,low=99,close=100,ema20=90,atr14=2)
        market={dates[0]:{'A':bar(),'B':bar()},dates[1]:{'A':bar(),'B':bar()},dates[2]:{'A':bar(),'B':bar()}}
        signals={dates[0]:[('A','rsi_momentum',90,2),('B','rsi_momentum',80,2)]}
        cfg={**CFG,'risk_per_trade':0.01,'risk_reward':100,'max_exposure':1,'strategy_allocation':{'rsi_momentum':1}}
        normal=simulate(market,signals,{},cfg,['rsi_momentum'])[2]
        limited=simulate(market,signals,{},cfg,['rsi_momentum'],management={'max_trades_per_month':1})[2]
        self.assertEqual(len(normal),2)
        self.assertEqual(len(limited),1)


if __name__=='__main__':unittest.main()

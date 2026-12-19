import json
import unittest
from datetime import date,timedelta
from pathlib import Path
from cost_model import trade_cost
from execution import exit_decision, fill_entry
from portfolio import size_position
from backtest import simulate
from performance import summarize
from regime_analysis import classify_benchmark

CFG=json.loads((Path(__file__).resolve().parents[1]/'backtest_config.json').read_text())


def bar(op=100,high=105,low=95,close=101,ema20=90,atr14=2):
    return dict(open=op,high=high,low=low,close=close,ema20=ema20,atr14=atr14)


class BacktestTests(unittest.TestCase):
    def test_cost_components_and_cash_limit(self):
        c=CFG['costs']
        self.assertGreater(trade_cost(10000,'sell',c),trade_cost(10000,'buy',c))
        self.assertLessEqual(size_position(1000,1000,0,0,'rsi_momentum',100,2,
            {**CFG,'strategy_allocation':{'rsi_momentum':1}})*100,1000)

    def test_ambiguous_bar_and_gap(self):
        p=dict(stop=95,target=110,held=1)
        self.assertEqual(exit_decision(p,bar(op=100,high=112,low=94),CFG)[1],'ambiguous_stop_first')
        self.assertEqual(exit_decision(p,bar(op=90,high=112,low=89),CFG)[1],'stop_gap')

    def test_next_session_entry_and_missing_open(self):
        a,b,c=[date(2020,1,1)+timedelta(days=i) for i in range(3)]
        cfg={**CFG,'strategy_allocation':{'rsi_momentum':1},'max_exposure':1,'risk_per_trade':0.1}
        bars={a:{'ABC':bar()},b:{'ABC':bar(op=102,high=104,low=100,close=103)},c:{'ABC':bar(op=103,low=100)}}
        signals={a:[('ABC','rsi_momentum',80,2)]}
        trades,curve,open_pos=simulate(bars,signals,{},cfg,['rsi_momentum'])
        self.assertEqual(open_pos['ABC']['entry_date'],str(b))
        self.assertGreater(open_pos['ABC']['entry_price'],102)
        bars[b]={}
        self.assertEqual(simulate(bars,signals,{},cfg,['rsi_momentum'])[2],{})

    def test_split_and_unresolved_action(self):
        a,b,c=[date(2020,1,1)+timedelta(days=i) for i in range(3)]
        cfg={**CFG,'strategy_allocation':{'rsi_momentum':1},'max_exposure':1,'risk_per_trade':0.1}
        bars={a:{'ABC':bar()},b:{'ABC':bar(op=100,high=102,low=99)},c:{'ABC':bar(op=50,high=51,low=49,close=50)}}
        sig={a:[('ABC','rsi_momentum',80,2)]}
        _,_,pos=simulate(bars,sig,{(c,'ABC'):[('split',None,None,10,5)]},cfg,['rsi_momentum'])
        self.assertFalse(pos['ABC']['unresolved_action'])
        self.assertGreater(pos['ABC']['shares'],1)
        bars[c]={'ABC':bar(op=100,high=102,low=99)}
        _,_,pos=simulate(bars,sig,{(c,'ABC'):[('demerger',None,None,None,None)]},cfg,['rsi_momentum'])
        self.assertTrue(pos['ABC']['unresolved_action'])

    def test_metrics_and_regime_warmup(self):
        curve=[{'date':'2020-01-01','equity':100,'exposure':0,'contribution':0},
               {'date':'2020-01-02','equity':90,'exposure':0,'contribution':0}]
        self.assertAlmostEqual(summarize([],curve,100)['maximum_drawdown'],-0.1)
        curve[-1]['missing_position_bars']=1
        self.assertFalse(summarize([],curve,100)['final_valuation_verified'])
        r=classify_benchmark([(i,100+i) for i in range(3)],window=2)
        self.assertIsNone(r[1]);self.assertEqual(r[2],'sideways')

    def test_series_change_uses_real_bar_for_existing_position(self):
        a,b,c=[date(2020,1,1)+timedelta(days=i) for i in range(3)]
        cfg={**CFG,'strategy_allocation':{'rsi_momentum':1},'max_exposure':1,'risk_per_trade':0.1}
        bars={a:{'ABC':bar()},b:{'ABC':bar(op=100,high=101,low=99)},
              c:{'ABC':{**bar(op=80,high=82,low=79,close=80),'series':'BE'}}}
        trades,curve,pos=simulate(bars,{a:[('ABC','rsi_momentum',80,2)]},{},cfg,['rsi_momentum'])
        self.assertEqual(trades[0]['exit_date'],str(c))
        self.assertEqual(trades[0]['exit_reason'],'stop_gap')
        self.assertTrue(trades[0]['series_transition'])
        self.assertEqual(curve[-1]['missing_position_bars'],0)

    def test_open_sizing_ignores_same_day_close(self):
        a,b=[date(2020,1,1)+timedelta(days=i) for i in range(2)]
        cfg={**CFG,'risk_per_trade':0.03,'max_positions':2,'max_exposure':0.9,
             'risk_reward':100,'strategy_allocation':{'rsi_momentum':0.5,'nr_breakout':0.5}}
        bars={a:{'AAA':bar(),'BBB':bar()},
              b:{'AAA':bar(op=100,high=120,low=99,close=120),
                 'BBB':bar(op=100,high=101,low=99,close=100)}}
        sig={a:[('AAA','rsi_momentum',90,2),('BBB','nr_breakout',80,2)]}
        legacy=simulate(bars,sig,{},cfg,list(cfg['strategy_allocation']),sizing_mode='legacy')[2]
        corrected=simulate(bars,sig,{},cfg,list(cfg['strategy_allocation']),sizing_mode='prior_close')[2]
        self.assertGreater(corrected['BBB']['shares'],legacy['BBB']['shares'])


if __name__=='__main__':unittest.main()

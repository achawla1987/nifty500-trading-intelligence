import json
import unittest
from pathlib import Path
import duckdb
from strategies import nr_breakout, rsi_momentum, adr_expansion, score
from screen import screen

ROOT = Path(__file__).resolve().parents[1]
CFG = json.loads((ROOT/'strategy_config.json').read_text())


def row(day, **kw):
    x=dict(date=day,open=99,high=101,low=98,close=100,ema20=95,ema50=90,
           rsi14=60,adr5=2,adr20=3,nr4=False,nr7=False,relative_volume=1.5,
           delivery_trend=2,unresolved_action=False)
    x.update(kw)
    return x


class StrategyTests(unittest.TestCase):
    def test_nr_setup_and_confirmation(self):
        history=[row(i,high=103) for i in range(8)]
        history[-1]=row(8,high=102,nr4=True)
        self.assertEqual(nr_breakout(history,CFG['nr_breakout']).status,'setup')
        history.append(row(9,high=106,close=105,relative_volume=1.6))
        decision=nr_breakout(history,CFG['nr_breakout'])
        self.assertEqual(decision.status,'confirmed')
        self.assertEqual((decision.setup_date,decision.confirmation_date),('8','9'))
        history[-1]['relative_volume']=None
        self.assertNotEqual(nr_breakout(history,CFG['nr_breakout']).status,'confirmed')

    def test_momentum_and_adr(self):
        a=row(1,close=99,adr5=2,adr20=3,high=101,low=99)
        b=row(2,close=101,high=104,low=100)
        self.assertEqual(rsi_momentum([a,b],CFG['rsi_momentum']).status,'confirmed')
        self.assertEqual(adr_expansion([a,b],CFG['adr_expansion']).status,'confirmed')
        b['rsi14']=None
        self.assertEqual(rsi_momentum([a,b],CFG['rsi_momentum']).status,'rejected')

    def test_missing_score_is_zero(self):
        x=row(1,ema20=None,ema50=None,rsi14=None,adr5=None,adr20=None,nr4=None,
              relative_volume=None,delivery_trend=None)
        self.assertEqual(score(x,CFG['scoring']),(0.0,list(CFG['scoring'])))
        self.assertGreater(score(row(1),CFG['scoring'])[0],0)

    @unittest.skipUnless((ROOT/'data'/'nifty500.duckdb').exists(),'local data absent')
    def test_historical_membership_and_repeatability(self):
        con=duckdb.connect(str(ROOT/'data'/'nifty500.duckdb'),read_only=True)
        try:
            a=screen('2020-06-01',CFG,con)
            b=screen('2020-06-01',CFG,con)
            self.assertEqual(a,b)
            self.assertEqual(len({r['symbol'] for r in a}),509)
            self.assertEqual(len({r['symbol'] for r in screen('2026-10-30',CFG,con)}),499)
        finally: con.close()


if __name__=='__main__':unittest.main()

import json
import unittest
from pathlib import Path
from cost_model import trade_cost
from trade_diagnostics import infer_entry_shares


class ForensicTests(unittest.TestCase):
    def test_entry_shares_recovered_after_bonus_or_split(self):
        cfg=json.loads((Path(__file__).resolve().parents[1]/'backtest_config.json').read_text())['costs']
        for shares,price in ((2,1670.9),(1060,4.7),(50,60.5)):
            debit=shares*price+trade_cost(shares*price,'buy',cfg)
            self.assertEqual(infer_entry_shares(debit,price,cfg),shares)


if __name__=='__main__':unittest.main()

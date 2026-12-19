"""Independent Decimal reconciliation and ex-ante trade economics."""
import csv
import json
from collections import defaultdict
from decimal import Decimal as D
from pathlib import Path

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'data'/'forensics'


def dec(v):return D(str(v))


def expected_charge(gross,side,config):
    c={k:dec(v) for k,v in config.items()}
    broker=min(c['brokerage_cap_per_order'],gross*c['brokerage_bps']/D(10000))
    stt=gross*c['stt_'+side+'_bps']/D(10000)
    exchange=gross*c['exchange_bps']/D(10000)
    sebi=gross*c['sebi_bps']/D(10000)
    stamp=gross*c['stamp_buy_bps']/D(10000) if side=='buy' else D(0)
    dp=c['dp_sell_flat'] if side=='sell' else D(0)
    gst=(broker+exchange+sebi+dp)*c['gst_rate']
    return {'brokerage':broker,'stt':stt,'exchange':exchange,'sebi':sebi,'stamp':stamp,'dp':dp,'gst':gst}


def cost(gross,side,config):return sum(expected_charge(gross,side,config).values())


def break_even_sell_trigger(entry_debit,shares,slip,config):
    low=D(0);high=entry_debit/dec(shares)*D(2)
    for _ in range(80):
        mid=(low+high)/2
        proceeds=mid*(D(1)-slip)*shares
        if proceeds-cost(proceeds,'sell',config)<entry_debit:low=mid
        else:high=mid
    return (low+high)/2


def save(path,rows):
    if not rows:return
    with path.open('w',newline='',encoding='utf8') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)


def main():
    cfg=json.loads((ROOT/'backtest_config.json').read_text())
    c=cfg['costs'];slip=dec(cfg['slippage_bps'])/D(10000)
    profile=json.loads((ROOT/'broker_cost_profiles.json').read_text())['fyers_current_reference']['intraday']
    reconciled=[];economics=[];summary=[];same_day=[]
    for name in ('nr_breakout','rsi_momentum','adr_expansion','combined'):
        with (OUT/(name+'_trades_enriched.csv')).open(newline='',encoding='utf8') as f:
            trades=list(csv.DictReader(f))
        byside=defaultdict(lambda:D(0))
        for t in trades:
            entry_shares=dec(t['entry_shares']);exit_shares=dec(t['shares'])
            entry=dec(t['entry_price']);exit=dec(t['exit_price'])
            debit=dec(t['entry_total']);net=dec(t['net_pnl'])
            buy_gross=entry*entry_shares;sell_gross=exit*exit_shares
            buy_components=expected_charge(buy_gross,'buy',c)
            sell_components=expected_charge(sell_gross,'sell',c)
            expected_buy=sum(buy_components.values());expected_sell=sum(sell_components.values())
            actual_buy=debit-buy_gross
            actual_sell=sell_gross-(debit+net)
            row={'portfolio':name,'symbol':t['symbol'],'entry_date':t['entry_date'],'exit_date':t['exit_date'],
                'entry_shares':entry_shares,'exit_shares':exit_shares,'buy_turnover':buy_gross,'sell_turnover':sell_gross,
                'expected_buy':expected_buy,'actual_buy':actual_buy,'buy_error':actual_buy-expected_buy,
                'expected_sell':expected_sell,'actual_sell':actual_sell,'sell_error':actual_sell-expected_sell,
                'expected_total':expected_buy+expected_sell,'actual_total':actual_buy+actual_sell,
                'total_error':actual_buy+actual_sell-expected_buy-expected_sell}
            reconciled.append(row)
            if t['entry_date']==t['exit_date']:
                current_intraday=cost(buy_gross,'buy',profile)+cost(sell_gross,'sell',profile)
                same_day.append({'portfolio':name,'symbol':t['symbol'],'date':t['entry_date'],
                    'saved_delivery_charge':expected_buy+expected_sell,
                    'current_FYERS_intraday_charge':current_intraday,
                    'fixed_trade_cost_reduction':expected_buy+expected_sell-current_intraday,
                    'saved_net_pnl':net,'counterfactual_net_pnl':net+expected_buy+expected_sell-current_intraday})
            for side,components in (('buy',buy_components),('sell',sell_components)):
                for key,value in components.items():byside[side+'_'+key]+=value
            atr=dec(t['atr14']) if t.get('atr14') not in ('',None,'None') else None
            risk_per_share=atr*dec(cfg['atr_stop_multiplier']) if atr is not None else None
            target_trigger=entry+dec(cfg['risk_reward'])*risk_per_share if risk_per_share is not None else None
            stop_trigger=entry-risk_per_share if risk_per_share is not None else None
            target_fill=target_trigger*(D(1)-slip) if target_trigger is not None else None
            stop_fill=stop_trigger*(D(1)-slip) if stop_trigger is not None else None
            target_gross=target_fill*entry_shares if target_fill is not None else None
            stop_gross=stop_fill*entry_shares if stop_fill is not None else None
            target_sell_cost=cost(target_gross,'sell',c) if target_gross is not None else None
            stop_sell_cost=cost(stop_gross,'sell',c) if stop_gross is not None and stop_gross>0 else None
            gross_reward=(target_trigger-entry)*entry_shares if target_trigger is not None else None
            initial_risk=risk_per_share*entry_shares if risk_per_share is not None else None
            net_reward=target_gross-target_sell_cost-debit if target_gross is not None else None
            net_stop_loss=debit-(stop_gross-stop_sell_cost) if stop_sell_cost is not None else None
            breakeven=break_even_sell_trigger(debit,entry_shares,slip,c)
            raw_entry=entry/(D(1)+slip)
            economics.append({'portfolio':name,'symbol':t['symbol'],'signal_date':t['signal_date'],
                'entry_date':t['entry_date'],'entry_shares':entry_shares,'entry_price':entry,
                'signal_atr14':atr,'initial_risk_rupees':initial_risk,'gross_expected_reward_rupees':gross_reward,
                'expected_roundtrip_cost_at_target':expected_buy+target_sell_cost if target_sell_cost is not None else None,
                'net_expected_reward_rupees':net_reward,
                'net_reward_to_risk':net_reward/net_stop_loss if net_stop_loss and net_stop_loss>0 else None,
                'reward_to_cost':gross_reward/(expected_buy+target_sell_cost) if gross_reward is not None and target_sell_cost is not None and expected_buy+target_sell_cost>0 else None,
                'break_even_sell_trigger':breakeven,'minimum_move_from_raw_open_pct':D(100)*(breakeven/raw_entry-D(1)),
                'expected_reward_below_cost':net_reward is not None and net_reward<=0,
                'realized_net_pnl':net,'holding_sessions':t['holding_sessions']})
        summary.append({'portfolio':name,'trades':len(trades),**byside,
            'total_expected_charges':sum(byside.values()),
            'total_reconciliation_abs_error':sum(abs(dec(r['total_error'])) for r in reconciled if r['portfolio']==name)})
    save(ROOT/'COST_RECONCILIATION.csv',reconciled)
    save(ROOT/'TRADE_ECONOMICS.csv',economics)
    save(ROOT/'STRATEGY_COST_COMPARISON.csv',summary)
    save(ROOT/'data'/'forensics'/'same_day_FYERS_cost_scenario.csv',same_day)
    print('reconciled',len(reconciled),'trade rows')


if __name__=='__main__':main()

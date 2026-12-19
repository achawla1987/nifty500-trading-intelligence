"""Discovery-only recovery after unresolved actions, using the indicator engine."""
from indicators import calculate
from multi_timeframe import adjusted_bars, adjustment_factor, completed_weekly_bars


def prepare_stock(raw, actions, stored_indicator, asof, min_clean_bars=253, min_complete_weeks=40,
                  force_recompute=False, recompute_reason=None):
    """Return adjusted bars, usable indicator row or None, and quality metadata.

    An unsupported action severs the comparable price series. The latest
    post-event segment must independently satisfy every long warm-up window.
    """
    bad=[a for a in actions if a['ex_date']<=asof and adjustment_factor(a) is None]
    last_bad=max((a['ex_date'] for a in bad),default=None)
    if last_bad is None and not force_recompute:
        bars,unknown=adjusted_bars(raw,actions)
        weeks=len(completed_weekly_bars(bars,asof))
        enough=len(raw)>=min_clean_bars and weeks>=min_complete_weeks
        usable=stored_indicator if enough and not stored_indicator.get('unresolved_action') and not unknown else None
        status=('stored' if usable else 'insufficient_warmup' if not enough else
                'unresolved flag without usable action metadata')
        return bars,usable,{'status':status,
                            'last_unresolved_action':None,'clean_sessions':len(raw),
                            'clean_complete_weeks':weeks}
    clean=[r for r in raw if last_bad is None or r['date']>=last_bad]
    later_actions=[a for a in actions if last_bad is None or a['ex_date']>last_bad]
    bars,unknown=adjusted_bars(clean,later_actions)
    weeks=len(completed_weekly_bars(bars,asof))
    reason_prefix=recompute_reason or 'isin_bridge'
    quality={'status':'post_action_insufficient_warmup' if last_bad else f'{reason_prefix}_insufficient_warmup','last_unresolved_action':last_bad,
             'clean_sessions':len(clean),'clean_complete_weeks':weeks}
    if unknown or len(clean)<min_clean_bars or weeks<min_complete_weeks:
        return bars,None,quality
    events=[(a['ex_date'],a['type'],a.get('ratio_num'),a.get('ratio_den'),
             a.get('face_value_from'),a.get('face_value_to')) for a in later_actions]
    inputs=[(r['date'],r['open'],r['high'],r['low'],r['close'],r['volume'],r.get('delivery_pct')) for r in clean]
    computed=list(calculate(inputs,events))
    if len(computed)!=len(clean) or computed[-1]['ema200'] is None or computed[-1]['unresolved_action']:
        quality['status']='post_action_recalculation_incomplete'
        return bars,None,quality
    quality['status']='post_action_recomputed' if last_bad else f'{reason_prefix}_recomputed'
    return bars,{**stored_indicator,**computed[-1]},quality

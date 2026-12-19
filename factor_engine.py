"""Explainable, fixed-denominator discovery factors. No trade signals."""

COMPONENT_WEIGHTS={
 'daily EMA alignment':('trend',0.5),'price above EMA20':('trend',0.15),'weekly trend':('trend',0.35),
 'NIFTY 500 1m relative strength':('relative_strength',0.2),
 'NIFTY 500 3m relative strength':('relative_strength',0.3),
 'NIFTY 500 6m relative strength':('relative_strength',0.3),
 'NIFTY 500 12m relative strength':('relative_strength',0.2),
 'daily RSI':('momentum',0.25),'weekly RSI':('momentum',0.25),
 '21-session price momentum':('momentum',0.3),'momentum acceleration':('momentum',0.2),
 'relative volume':('accumulation',0.3),'delivery trend':('accumulation',0.25),
 'delivery percentage':('accumulation',0.15),'up-day volume expansion':('accumulation',0.3),
 'high or resistance proximity':('structure_volatility',0.45),
 'volatility contraction':('structure_volatility',0.25),
 'higher highs and lows':('structure_volatility',0.3),
}


def clamp(value, low=0.0, high=1.0):
    return max(low,min(high,value))


def structure_features(bars, cfg):
    if not bars:return {}
    current=bars[-1]; prior=bars[:-1]
    high52=max((x['high'] for x in prior[-252:]),default=None) if len(prior)>=252 else None
    range20=prior[-20:] if len(prior)>=20 else []
    resistance=max((x['high'] for x in range20),default=None)
    support=min((x['low'] for x in range20),default=None)
    hhhl=(len(prior)>=20 and max(x['high'] for x in prior[-10:])>max(x['high'] for x in prior[-20:-10])
          and min(x['low'] for x in prior[-10:])>min(x['low'] for x in prior[-20:-10]))
    return {'prior_52w_high':high52,'distance_52w_high_pct':100*(current['close']/high52-1) if high52 else None,
            'prior_20d_resistance':resistance,'prior_20d_support':support,
            'breakout_proximity_pct':100*(current['close']/resistance-1) if resistance else None,
            'higher_highs_lows':hhhl if len(prior)>=20 else None,
            'consolidation_width_pct':100*(resistance-support)/support if support and support>0 else None}


def _part(value, label, missing, evidence):
    if value is None:missing.append(label);return 0
    evidence.append(f'{label}={round(value,3)}')
    return clamp(value)


def calculate_factors(row, weekly, rs, features, bars, cfg):
    missing=[]; evidence=[]; factors={}
    if row.get('ema20') is not None and row.get('ema50') is not None and row.get('ema200') is not None:
        align=1.0 if row['ema20']>row['ema50']>row['ema200'] else 0.5 if row['ema20']>row['ema50'] else 0
        above=1.0 if row['close']>row['ema20'] else 0
        daily_trend='up' if row['close']>row['ema20']>row['ema50']>row['ema200'] else 'down' if row['close']<row['ema20']<row['ema50']<row['ema200'] else 'mixed'
    else:align=above=None;daily_trend=None
    weekly_trend=weekly.get('weekly_trend')
    factors['trend']=100*(0.5*_part(align,'daily EMA alignment',missing,evidence)+
        0.15*_part(above,'price above EMA20',missing,evidence)+
        0.35*_part(None if weekly_trend is None else 1 if weekly_trend=='up' else 0.5 if weekly_trend=='mixed' else 0,'weekly trend',missing,evidence))

    def rs_scale(key):
        value=rs.get(key)
        return None if value is None else clamp((value+cfg['rs_neutral_band_pct'])/(2*cfg['rs_neutral_band_pct']))
    # A single broad-market reference prevents NIFTY 50/500 and sector
    # correlations from receiving duplicate weight. The other ratios remain
    # visible in output, but do not affect the cross-industry score.
    factors['relative_strength']=100*sum(weight*_part(rs_scale(f'rs_nifty500_{label}'),f'NIFTY 500 {label} relative strength',missing,evidence)
        for label,weight in [('1m',0.2),('3m',0.3),('6m',0.3),('12m',0.2)])

    rsi=row.get('rsi14');wrsi=weekly.get('weekly_rsi14')
    rsi_value=None if rsi is None else clamp((rsi-40)/30)
    wrsi_value=None if wrsi is None else clamp((wrsi-40)/30)
    roc21=100*(bars[-1]['close']/bars[-22]['close']-1) if len(bars)>=22 else None
    roc63=100*(bars[-1]['close']/bars[-64]['close']-1) if len(bars)>=64 else None
    roc_value=None if roc21 is None or roc63 is None else clamp(0.5+roc21/(2*cfg['momentum_scale_pct']))
    acceleration=None if roc21 is None or roc63 is None else clamp(0.5+(roc21-roc63/3)/(2*cfg['momentum_scale_pct']))
    factors['momentum']=100*(0.25*_part(rsi_value,'daily RSI',missing,evidence)+
        0.25*_part(wrsi_value,'weekly RSI',missing,evidence)+
        0.3*_part(roc_value,'21-session price momentum',missing,evidence)+
        0.2*_part(acceleration,'momentum acceleration',missing,evidence))

    rv=row.get('relative_volume');delivery=row.get('delivery_pct');dt=row.get('delivery_trend')
    price_volume=(1.0 if len(bars)>1 and bars[-1]['close']>bars[-2]['close'] and rv is not None and rv>=cfg['volume_expansion_min'] else 0.0) if rv is not None and len(bars)>1 else None
    factors['accumulation']=100*(0.3*_part(None if rv is None else clamp(rv/2),'relative volume',missing,evidence)+
        0.25*_part(None if dt is None else clamp(0.5+dt/20),'delivery trend',missing,evidence)+
        0.15*_part(None if delivery is None else clamp(delivery/100),'delivery percentage',missing,evidence)+
        0.3*_part(price_volume,'up-day volume expansion',missing,evidence))

    distance=features.get('distance_52w_high_pct');prox=features.get('breakout_proximity_pct')
    high_component=None if distance is None or prox is None else clamp(1+max(distance,prox)/cfg['structure_distance_scale_pct'])
    contraction=(1.0 if row.get('nr4') or row.get('nr7') or row.get('bb_squeeze') else 0.0) if row.get('nr4') is not None and row.get('bb_squeeze') is not None else None
    hh=features.get('higher_highs_lows')
    factors['structure_volatility']=100*(0.45*_part(high_component,'high or resistance proximity',missing,evidence)+
        0.25*_part(contraction,'volatility contraction',missing,evidence)+
        0.3*_part(None if hh is None else float(hh),'higher highs and lows',missing,evidence))

    weights=cfg['factor_weights'];total=sum(weights.values())
    overall=sum(factors[key]*weight for key,weight in weights.items())/total
    contributions={key:round(factors[key]*weight/total,2) for key,weight in weights.items()}
    missing_capacity=sum(100*weights[COMPONENT_WEIGHTS[label][0]]/total*COMPONENT_WEIGHTS[label][1]
                         for label in missing)
    order=sorted(factors,key=lambda key:(factors[key],key))
    def describe(key):return f'{key}: {factors[key]:.1f}/100, {contributions[key]:.2f}/{100*weights[key]/total:.2f} points'
    return {'overall_score':round(overall,2),'factor_scores':{k:round(v,2) for k,v in factors.items()},
            'factor_contributions':contributions,'score_coverage_pct':round(100-missing_capacity,2),
            'positive_contributors':[describe(key) for key in reversed(order[-2:])],
            'negative_contributors':[describe(key) for key in order[:2]],
            'missing_components':missing,'evidence':evidence,'daily_trend':daily_trend,
            'momentum_21d_pct':roc21,'momentum_63d_pct':roc63,
            'momentum_acceleration_pct':roc21-roc63/3 if roc21 is not None and roc63 is not None else None}

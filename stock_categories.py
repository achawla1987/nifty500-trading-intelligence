"""Transparent, overlapping discovery labels."""


def classify(row,weekly,rs,features,factors,cfg):
    labels=[]; why=[]; rules=cfg['categories']
    scores=factors['factor_scores']
    if factors['daily_trend']=='up' and weekly.get('weekly_trend')=='up' and scores['trend']>=rules['strong_trend_min']:
        labels.append('Strong Trend');why.append('daily and completed-week trends align')
    if row.get('rsi14') is not None and rules['emerging_rsi_min']<=row['rsi14']<=rules['emerging_rsi_max'] and (factors['momentum_21d_pct'] or 0)>0 and scores['momentum']>=rules['emerging_momentum_min']:
        labels.append('Emerging Momentum');why.append('positive price momentum with RSI support')
    if rs.get('rs_nifty500_3m') is not None and rs['rs_nifty500_3m']>=rules['rs_leader_3m_min_pct'] and rs.get('rs_nifty50_3m') is not None and rs['rs_nifty50_3m']>0:
        labels.append('Relative Strength Leader');why.append('3-month outperformance versus NIFTY 500 and NIFTY 50')
    if features.get('breakout_proximity_pct') is not None and features['breakout_proximity_pct']>=-rules['breakout_distance_pct'] and factors['daily_trend']!='down':
        labels.append('Breakout Candidate');why.append('near or above prior 20-session high')
    if features.get('consolidation_width_pct') is not None and features['consolidation_width_pct']<=rules['consolidation_width_max_pct'] and (row.get('nr4') or row.get('nr7') or row.get('bb_squeeze')):
        labels.append('Consolidation Candidate');why.append('narrow prior range with volatility contraction')
    if row.get('relative_volume') is not None and row['relative_volume']>=rules['accumulation_relative_volume_min'] and row.get('delivery_trend') is not None and row['delivery_trend']>0 and factors['momentum_21d_pct'] is not None and factors['momentum_21d_pct']>0:
        labels.append('Accumulation Candidate');why.append('rising price, volume and delivery participation')
    if factors['daily_trend']=='down' or (row.get('ema20') is not None and row['close']<row['ema20'] and row.get('rsi14') is not None and row['rsi14']<rules['weakening_rsi_max']):
        labels.append('Weakening Trend');why.append('daily trend or momentum weakened')
    return labels,why

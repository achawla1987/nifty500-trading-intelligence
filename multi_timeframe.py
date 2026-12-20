"""Completed-week analysis using existing daily OHLCV and indicator formulas."""
from collections import defaultdict

from indicators import calculate


def adjustment_factor(event):
    kind=event['type']
    if kind=='split' and event.get('face_value_from') and event.get('face_value_to'):
        return event['face_value_to']/event['face_value_from']
    if kind=='bonus' and event.get('ratio_num') and event.get('ratio_den'):
        return event['ratio_den']/(event['ratio_num']+event['ratio_den'])
    return None


def adjusted_bars(rows, actions):
    """Convert completed raw bars to last bar's share basis; flag unknown actions."""
    events=sorted(actions,key=lambda x:x['ex_date'],reverse=True)
    factor=1.0; out=[]; unresolved=[];event_index=0
    for row in reversed(rows):
        while event_index<len(events) and events[event_index]['ex_date']>row['date']:
            event=events[event_index];event_index+=1
            value=adjustment_factor(event)
            if value is None or value<=0:unresolved.append(event['ex_date'])
            else:factor*=value
        converted=dict(row)
        for field in ('open','high','low','close'):
            converted[field]=row[field]*factor if row[field] is not None else None
        converted['volume']=row['volume']/factor if row.get('volume') is not None else None
        out.append(converted)
    # Events on or before the earliest observed bar do not affect comparisons
    # among the loaded bars.
    return list(reversed(out)),unresolved


def ema_series(values, period):
    result=[]; current=None
    for i,value in enumerate(values):
        if current is None and i==period-1:current=sum(values[:period])/period
        elif current is not None:current+=2/(period+1)*(value-current)
        result.append(current)
    return result


def completed_weekly_bars(rows, asof):
    """Exclude the request date's ISO week, including its Friday."""
    current_week=asof.isocalendar()[:2]
    weeks=defaultdict(list)
    for row in rows:
        day=row['date']
        if day>asof or day.isocalendar()[:2]>=current_week:continue
        weeks[day.isocalendar()[:2]].append(row)
    result=[]
    for week,items in sorted(weeks.items()):
        items.sort(key=lambda x:x['date'])
        result.append({'date':items[-1]['date'],'open':items[0]['open'],
                       'high':max(x['high'] for x in items),'low':min(x['low'] for x in items),
                       'close':items[-1]['close'],'volume':(sum(x['volume'] for x in items)
                           if all(x.get('volume') is not None for x in items) else None),
                       'sessions':len(items)})
    return result


def weekly_snapshot(rows, asof):
    bars=completed_weekly_bars(rows,asof)
    if not bars:return {'weekly_date':None,'weekly_trend':None}
    closes=[x['close'] for x in bars]
    ema10=ema_series(closes,10)[-1]
    ema20=ema_series(closes,20)[-1]
    ema40=ema_series(closes,40)[-1]
    indicator_rows=[(b['date'],b['open'],b['high'],b['low'],b['close'],b['volume'],None) for b in bars]
    calculated=list(calculate(indicator_rows))
    rsi=calculated[-1]['rsi14'] if calculated else None
    close=closes[-1]
    trend=(None if ema40 is None else
           'up' if close>ema10>ema20>ema40 else
           'down' if close<ema10<ema20<ema40 else 'mixed')
    return {'weekly_date':str(bars[-1]['date']),'weekly_close':close,'weekly_ema10':ema10,
            'weekly_ema20':ema20,'weekly_ema40':ema40,'weekly_rsi14':rsi,
            'weekly_momentum_4w_pct':100*(close/closes[-5]-1) if len(closes)>=5 else None,
            'weekly_momentum_13w_pct':100*(close/closes[-14]-1) if len(closes)>=14 else None,
            'weekly_trend':trend,'weekly_bar_count':len(bars)}

"""Point-in-time stock return ratios against official price indices."""

HORIZONS={'1m':21,'3m':63,'6m':126,'12m':252}

def relative_return(rows, benchmark, periods, end_offset=0):
    """Return percent excess by compounded price ratio, on exact stock dates."""
    last=len(rows)-1-end_offset; first=last-periods
    if first<0:return None
    end=rows[last]; start=rows[first]
    a=benchmark.get(end['date']); b=benchmark.get(start['date'])
    if a is None or b is None or b<=0 or a<=0 or start['close']<=0:return None
    return 100*((end['close']/start['close'])/(a/b)-1)


def stock_relative_strength(rows, benchmarks, sector_index=None, unresolved_dates=()):
    result={}
    if not rows:return result
    for label,periods in HORIZONS.items():
        interval=rows[-periods-1]['date'] if len(rows)>periods else None
        blocked=interval is not None and any(interval<day<=rows[-1]['date'] for day in unresolved_dates)
        for index,key in [('Nifty 50','nifty50'),('Nifty 500','nifty500'),(sector_index,'sector')]:
            result[f'rs_{key}_{label}']=(None if blocked or index is None else
                                         relative_return(rows,benchmarks.get(index,{}),periods))
    index=benchmarks.get('Nifty 500',{})
    result['rs_nifty500_1m_change']=(None if len(rows)<43 else
        None if any(rows[-43]['date']<day<=rows[-1]['date'] for day in unresolved_dates) else
        _difference(relative_return(rows,index,21),relative_return(rows,index,21,21)))
    return result


def _difference(a,b):
    return a-b if a is not None and b is not None else None

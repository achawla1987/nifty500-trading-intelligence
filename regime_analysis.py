"""Optional benchmark-only market regime classification."""
def classify_benchmark(closes, window=200, neutral_band=0.05):
    """Chronological (date, close) points. Uses prior window only."""
    result={}
    history=[]
    for day,close in closes:
        if len(history)>=window:
            base=sum(history[-window:])/window
            ratio=close/base-1
            result[day]='bullish' if ratio>neutral_band else 'bearish' if ratio<-neutral_band else 'sideways'
        else:result[day]=None
        history.append(close)
    return result

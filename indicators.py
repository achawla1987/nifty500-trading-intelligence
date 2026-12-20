"""Point-in-time daily indicators over local DuckDB OHLCV views."""
from collections import deque
from datetime import date
from math import isfinite, sqrt


def mean(values, count):
    return sum(values) / count if len(values) == count and all(x is not None for x in values) else None


def calculate(rows, actions=()):
    """Yield indicator dictionaries. Rows are chronological completed daily bars.

    Actions are (ex_date, type, ratio_num, ratio_den, face_value_from,
    face_value_to). Existing state is converted to ex-date share units.
    """
    events = sorted(actions, key=lambda event: event[0])
    event_index = 0
    seen_first_bar = False
    closes = deque(maxlen=200)
    ranges = deque(maxlen=7)
    adr = deque(maxlen=20)
    vols = deque(maxlen=20)
    deliveries = deque(maxlen=20)
    bb = deque(maxlen=20)
    widths = deque(maxlen=120)
    ema = {20: None, 50: None, 200: None}
    avg_gain = avg_loss = avg_tr = None
    gains = deque(maxlen=14)
    losses = deque(maxlen=14)
    trs = deque(maxlen=14)
    previous = None
    count = 0
    unresolved = False
    for row in rows:
        day, op, hi, lo, close, volume, delivery_pct = row
        if not seen_first_bar:
            while event_index < len(events) and events[event_index][0] < day:
                event_index += 1
            seen_first_bar = True
        factor = 1.0
        while event_index < len(events) and events[event_index][0] <= day:
            event = events[event_index]
            event_index += 1
            _, kind, num, den, face_from, face_to = event
            if kind == "split" and face_from and face_to and face_from > 0 and face_to > 0:
                factor *= face_to / face_from
            elif kind == "bonus" and num and den and num > 0 and den > 0:
                factor *= den / (num + den)
            else:
                unresolved = True
        if factor != 1:
            closes = deque((x * factor for x in closes), maxlen=200)
            ranges = deque((x * factor for x in ranges), maxlen=7)
            bb = deque((x * factor for x in bb), maxlen=20)
            ema = {n: v * factor if v is not None else None for n, v in ema.items()}
            previous = previous * factor if previous is not None else None
            avg_tr = avg_tr * factor if avg_tr is not None else None
            trs = deque((x * factor for x in trs), maxlen=14)
            vols = deque((x / factor if x is not None else None for x in vols), maxlen=20)
            # RSI gains and losses both scale, preserving their ratio.
            avg_gain = avg_gain * factor if avg_gain is not None else None
            avg_loss = avg_loss * factor if avg_loss is not None else None
            gains = deque((x * factor for x in gains), maxlen=14)
            losses = deque((x * factor for x in losses), maxlen=14)
        valid = all(x is not None and isfinite(x) for x in (op, hi, lo, close)) and lo > 0 and lo <= min(op, close) <= hi and lo <= max(op, close) <= hi
        if not valid:
            previous = None
            closes.clear(); ranges.clear(); adr.clear(); vols.clear(); bb.clear(); widths.clear(); deliveries.clear()
            ema = {20: None, 50: None, 200: None}
            avg_gain = avg_loss = avg_tr = None
            gains.clear(); losses.clear(); trs.clear()
            count = 0
            continue
        count += 1
        day_range = hi - lo
        tr = max(day_range, abs(hi - previous), abs(lo - previous)) if previous is not None else None
        gain = max(close - previous, 0) if previous is not None else None
        loss = max(previous - close, 0) if previous is not None else None
        prior_vol = mean(vols, 20)
        for n in ema:
            if ema[n] is None:
                if len(closes) == n - 1:
                    ema[n] = (sum(closes) + close) / n
            else:
                ema[n] += (2 / (n + 1)) * (close - ema[n])
        if gain is not None:
            gains.append(gain); losses.append(loss); trs.append(tr)
            if avg_gain is None and len(gains) == 14:
                avg_gain, avg_loss, avg_tr = sum(gains) / 14, sum(losses) / 14, sum(trs) / 14
            elif avg_gain is not None:
                avg_gain = (avg_gain * 13 + gain) / 14
                avg_loss = (avg_loss * 13 + loss) / 14
                avg_tr = (avg_tr * 13 + tr) / 14
        rsi = None if avg_gain is None else (100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss))
        ranges.append(day_range)
        adr.append(100 * day_range / lo)
        bb.append(close)
        width = None
        if len(bb) == 20:
            center = sum(bb) / 20
            variance = sum((x - center) ** 2 for x in bb) / 20
            width = 400 * sqrt(variance) / center if center > 0 else None
        relative_volume = volume / prior_vol if volume is not None and isfinite(volume) and volume >= 0 and prior_vol and prior_vol > 0 else None
        delivery_trend = None
        if delivery_pct is not None and len(deliveries) == 20 and all(x is not None for x in deliveries):
            delivery_trend = delivery_pct - sum(deliveries) / 20
        squeeze = None
        if width is not None and len(widths) >= 20:
            ordered = sorted(widths)
            squeeze = width <= ordered[int(0.2 * (len(ordered)-1))]
        out = {"date": day, "ema20": ema[20], "ema50": ema[50], "ema200": ema[200],
               "rsi14": rsi, "atr14": avg_tr, "adr5": mean(deque(list(adr)[-5:]), 5),
               "adr10": mean(deque(list(adr)[-10:]), 10), "adr20": mean(adr, 20),
               "nr4": len(ranges) >= 4 and day_range <= min(list(ranges)[-4:]) if len(ranges) >= 4 else None,
               "nr7": len(ranges) == 7 and day_range <= min(ranges) if len(ranges) == 7 else None,
               "bb_width": width, "bb_squeeze": squeeze, "relative_volume": relative_volume,
               "volume_expansion": relative_volume is not None and relative_volume >= 1.5 if relative_volume is not None else None,
               "delivery_pct": delivery_pct, "delivery_trend": delivery_trend,
               "unresolved_action": unresolved, "history_count": count}
        yield out
        if width is not None:
            widths.append(width)
        closes.append(close); vols.append(volume if volume is not None and isfinite(volume) and volume >= 0 else None); deliveries.append(delivery_pct)
        previous = close

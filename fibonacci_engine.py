"""Confirmed-pivot Fibonacci research on existing adjusted completed candles.

This module does not score stocks or generate trades. Historical as-of calls
never inspect price rows after their requested date.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import defaultdict
from datetime import date, datetime, timezone
from math import isfinite
from pathlib import Path

import duckdb

from build_indicators import quarantine_null_isin_actions
from stock_ranking import select_isin_segment
from multi_timeframe import adjusted_bars, adjustment_factor, completed_weekly_bars
from discovery_data import available_snapshots, load_rankings

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data/nifty500.duckdb"
OUT = ROOT / "data/fibonacci"
CONFIG = ROOT / "fibonacci_config.json"


def load_config(path: Path = CONFIG) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def valid_bar(bar: dict) -> bool:
    values = [bar.get(k) for k in ("open", "high", "low", "close")]
    return (all(isinstance(x, (int, float)) and isfinite(x) for x in values)
            and values[2] > 0 and values[2] <= min(values[0], values[3])
            and max(values[0], values[3]) <= values[1]
            and isinstance(bar.get("volume"), (int, float))
            and isfinite(bar["volume"]) and bar["volume"] >= 0)


def detect_pivots(bars: list[dict], left: int, right: int,
                  available_dates: dict | None = None) -> list[dict]:
    """Strict extrema; tied highs/lows do not create a pivot."""
    pivots = []
    for i in range(left, len(bars)-right):
        if not all(valid_bar(b) for b in bars[i-left:i+right+1]):
            continue
        center = bars[i]
        for kind, field, compare in (("high", "high", lambda x, y: x > y),
                                     ("low", "low", lambda x, y: x < y)):
            if all(compare(center[field], bars[j][field]) for j in range(i-left, i+right+1) if j != i):
                confirmation = bars[i+right]["date"]
                available = (available_dates or {}).get(confirmation, confirmation)
                if available is not None:
                    pivots.append({"kind": kind, "index": i, "pivot_date": str(center["date"]),
                                   "confirmation_date": str(confirmation),
                                   "available_date": str(available), "price": float(center[field])})
    return pivots


def select_swing(pivots: list[dict], bars: list[dict], asof: str,
                 horizon: int, minimum_pct: float) -> dict | None:
    if len(bars) < horizon:
        return None
    first = len(bars)-horizon
    eligible = [p for p in pivots if p["index"] >= first and p["available_date"] <= asof]
    highs = [p for p in eligible if p["kind"] == "high"]
    lows = [p for p in eligible if p["kind"] == "low"]
    if not highs or not lows:
        return None
    high = max(highs, key=lambda p: (p["price"], p["index"]))
    low = min(lows, key=lambda p: (p["price"], -p["index"]))
    if high["index"] == low["index"] or low["price"] <= 0:
        return None
    span = high["price"] - low["price"]
    if span <= 0 or 100 * span / low["price"] < minimum_pct:
        return None
    return {"high": high, "low": low,
            "direction": "bullish" if low["index"] < high["index"] else "bearish",
            "span": span}


def levels(swing: dict, current: float, cfg: dict) -> list[dict]:
    low, high, span = swing["low"]["price"], swing["high"]["price"], swing["span"]
    bullish = swing["direction"] == "bullish"
    output = []
    for kind, ratios in (("retracement", cfg["retracements"]),
                         ("extension", cfg["extensions"])):
        for ratio in ratios:
            if kind == "retracement":
                price = high - span*ratio if bullish else low + span*ratio
            else:
                price = low + span*ratio if bullish else high - span*ratio
            if price <= 0:
                continue
            output.append({"kind": kind, "ratio": ratio, "price": price,
                           "distance_pct": 100*(current/price-1)})
    return output


def nearest(all_levels: list[dict], current: float) -> dict:
    supports = [r for r in all_levels if r["price"] <= current]
    resistances = [r for r in all_levels if r["price"] >= current]
    support = max(supports, key=lambda r: r["price"], default=None)
    resistance = min(resistances, key=lambda r: r["price"], default=None)
    return {"potential_support": support, "potential_resistance": resistance}


def confluence(all_levels: list[dict], cfg: dict) -> list[dict]:
    """Bounded clusters require at least two distinct confirmed anchor pairs."""
    unique = {}
    for row in all_levels:
        anchor = row.get("anchor_key", f"{row['timeframe']}:{row['horizon']}")
        unique.setdefault((anchor, row["kind"], row["ratio"]), row)
    rows = sorted(unique.values(), key=lambda r: r["price"])
    clusters = []
    for level in rows:
        if not clusters or 100 * (level["price"]-clusters[-1][0]["price"]) / level["price"] > cfg["cluster_tolerance_pct"]:
            clusters.append([level])
        else:
            clusters[-1].append(level)
    output = []
    for group in clusters:
        anchors = {r.get("anchor_key", f"{r['timeframe']}:{r['horizon']}") for r in group}
        if len(anchors) < 2:
            continue
        sources = {(r["timeframe"], r["horizon"]) for r in group}
        timeframes = {r["timeframe"] for r in group}
        spread = 100*(group[-1]["price"]-group[0]["price"])/group[-1]["price"]
        cross = len(timeframes) == 2 and spread <= cfg["daily_weekly_tolerance_pct"]
        output.append({"low": group[0]["price"], "high": group[-1]["price"],
                       "center": sum(r["price"] for r in group)/len(group),
                       "source_count": len(anchors), "daily_weekly": cross,
                       "sources": [f"{tf}/{h}" for tf, h in sorted(sources)]})
    return output


def analyze(daily: list[dict], asof: str, cfg: dict | None = None,
            market_sessions: list[str] | None = None) -> dict:
    """Analyze one adjusted stock series at an as-of close; no future bars."""
    cfg = cfg or load_config()
    daily = sorted((r for r in daily if str(r["date"]) <= asof), key=lambda r: r["date"])
    if not daily:
        return {"date": asof, "status": "missing_price", "timeframes": {},
                "confluence": [], "nearest": {"potential_support": None, "potential_resistance": None}}
    if str(daily[-1]["date"]) != asof:
        return {"date": asof, "status": "missing_current_price", "timeframes": {},
                "confluence": [], "nearest": {"potential_support": None, "potential_resistance": None}}
    last_invalid = max((i for i, r in enumerate(daily) if not valid_bar(r)), default=-1)
    if last_invalid >= 0:
        daily = daily[last_invalid+1:]
    if not daily:
        return {"date": asof, "status": "invalid_price", "timeframes": {},
                "confluence": [], "nearest": {"potential_support": None, "potential_resistance": None}}
    gap_reset = False
    if market_sessions:
        positions = {d: i for i, d in enumerate(market_sessions) if d <= asof}
        for i in range(len(daily)-1, 0, -1):
            left, right = str(daily[i-1]["date"]), str(daily[i]["date"])
            if left in positions and right in positions and positions[right]-positions[left] != 1:
                daily = daily[i:]
                gap_reset = True
                break
    current = daily[-1]["close"]
    weekly = completed_weekly_bars(daily, date.fromisoformat(asof))
    if weekly and market_sessions:
        first_week = weekly[0]["date"].isocalendar()[:2]
        expected = sum(date.fromisoformat(d).isocalendar()[:2] == first_week for d in market_sessions if d <= asof)
        if weekly[0]["sessions"] < expected:
            weekly = weekly[1:]
    available = {}
    week_first = {}
    for bar in daily:
        week_first.setdefault(bar["date"].isocalendar()[:2], str(bar["date"]))
    weeks = sorted(week_first)
    following = {week: week_first[weeks[i+1]] if i+1 < len(weeks) else None
                 for i, week in enumerate(weeks)}
    for bar in weekly:
        week = bar["date"].isocalendar()[:2]
        available[bar["date"]] = following.get(week)
    result = {"date": asof, "status": "available", "price": current,
              "gap_reset": gap_reset, "timeframes": {}, "confluence": [], "nearest": {}}
    all_levels = []
    for timeframe, bars, availability in (("daily", daily, None), ("weekly", weekly, available)):
        pivots = detect_pivots(bars, cfg["pivot_left"], cfg["pivot_right"], availability)
        result["timeframes"][timeframe] = {}
        for label, horizon in cfg["horizons"].items():
            swing = select_swing(pivots, bars, asof, horizon, cfg["minimum_swing_pct"])
            if swing is None:
                result["timeframes"][timeframe][label] = {
                    "status": "insufficient_history" if len(bars) < horizon else "no_confirmed_swing",
                    "sessions": len(bars), "levels": []}
                continue
            computed = levels(swing, current, cfg)
            for level in computed:
                key = f"{timeframe}:{swing['low']['pivot_date']}:{swing['high']['pivot_date']}"
                all_levels.append({**level, "timeframe": timeframe,
                                   "horizon": label, "anchor_key": key})
            result["timeframes"][timeframe][label] = {
                "status": "available", "sessions": len(bars),
                "direction": swing["direction"], "high": swing["high"],
                "low": swing["low"], "levels": computed}
    result["nearest"] = nearest(all_levels, current)
    result["confluence"] = confluence(all_levels, cfg)
    if not any(x["status"] == "available" for frame in result["timeframes"].values() for x in frame.values()):
        result["status"] = "no_confirmed_swing"
    return result


def _records(cursor):
    columns = [x[0] for x in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _market_sessions(con, day: str) -> list[str]:
    return [str(r[0]) for r in con.execute("""SELECT date FROM (
        SELECT DISTINCT date FROM latest_prices WHERE date<=? AND series='EQ'
        UNION SELECT date FROM market_indices WHERE index_name='Nifty 50' AND date<=?
        ) ORDER BY date""", [day, day]).fetchall()]


def _adjust(raw: list[dict], actions: list[dict], day: str) -> tuple[list[dict], dict]:
    bad = [a["ex_date"] for a in actions if adjustment_factor(a) is None]
    last_bad = max(bad, default=None)
    if last_bad:
        raw = [r for r in raw if r["date"] >= last_bad]
        actions = [a for a in actions if a["ex_date"] > last_bad]
    adjusted, unknown = adjusted_bars(raw, actions)
    return adjusted, {"last_unresolved_action": str(last_bad) if last_bad else None,
                      "adjustment_method": "existing split/bonus share-basis conversion; cut after unresolved action",
                      "unresolved_after_cut": bool(unknown)}


def analyze_asof(symbol: str, day: str, db_path: Path = DB,
                 cfg: dict | None = None) -> dict:
    """Any historical date from 2020 onward, with dated NIFTY 500 membership."""
    if day < "2020-01-01":
        raise ValueError("History begins 2020-01-01")
    cfg = cfg or load_config()
    with duckdb.connect(str(db_path), read_only=True) as con:
        member = con.execute("""SELECT 1 FROM membership WHERE symbol=?
            AND valid_from<=? AND (valid_to IS NULL OR valid_to>?) LIMIT 1""",
            [symbol, day, day]).fetchone()
        if not member:
            return {"date": day, "symbol": symbol, "status": "not_member_asof"}
        current = con.execute("""SELECT isin FROM latest_prices WHERE symbol=?
            AND series='EQ' AND date=? LIMIT 1""", [symbol, day]).fetchone()
        if current is None:
            return {"date": day, "symbol": symbol, "status": "missing_current_price"}
        isin = current[0]
        raw = _records(con.execute("""SELECT p.date,p.symbol,p.isin,p.open,p.high,p.low,p.close,p.volume,p.source
            FROM latest_prices p WHERE p.date<=? AND p.series='EQ' AND
            (p.symbol=? OR
             ((p.isin=? OR p.isin IS NULL) AND EXISTS (SELECT 1 FROM symbol_history h
                WHERE h.symbol=p.symbol AND h.isin=? AND p.date>=h.valid_from
                  AND (h.valid_to IS NULL OR p.date<=h.valid_to))))
            ORDER BY p.date,p.symbol""", [day, symbol, isin, isin]))
        if len({r["date"] for r in raw}) != len(raw):
            return {"date": day, "symbol": symbol, "status": "duplicate_alias_date"}
        raw = select_isin_segment(raw, isin, symbol=symbol)
        symbols = sorted({r["symbol"] for r in raw})
        actions = []
        if symbols and isin is not None:
            placeholders = ",".join("?" for _ in symbols)
            raw_actions = _records(con.execute(f"""SELECT isin,ex_date,type,ratio_num,ratio_den,
                face_value_from,face_value_to,source FROM latest_actions WHERE symbol IN ({placeholders})
                AND ex_date<=? AND (isin=? OR isin IS NULL)
                AND type IN ('split','bonus','demerger','merger','rights')
                ORDER BY ex_date""", [*symbols, day, isin]))
            valid_actions = quarantine_null_isin_actions(raw_actions, symbol=symbol)
            actions = [a for a in valid_actions if a.get("isin") == isin]
        sessions = _market_sessions(con, day)
    adjusted, quality = _adjust(raw, actions, day)
    result = analyze(adjusted, day, cfg, sessions)
    result.update(symbol=symbol, isin=isin, **quality)
    result["price_sources"] = sorted({r["source"] for r in raw if r.get("source")})
    result["action_sources"] = sorted({a["source"] for a in actions if a.get("source")})
    return result


def _snapshot_inputs(day: str, ranking_rows: list[dict], con) -> tuple[dict, dict, list[str]]:
    """One dated scan of price/action views for all ranked members."""
    selected = [r for r in ranking_rows if r.get("overall_rank") is not None or r.get("eligible")]
    con.execute("CREATE TEMP TABLE wanted (target VARCHAR, symbol VARCHAR, isin VARCHAR, valid_from DATE, valid_to DATE)")
    intervals = defaultdict(list)
    for symbol, isin, start, end in con.execute("SELECT symbol,isin,valid_from,valid_to FROM symbol_history").fetchall():
        intervals[(symbol, isin)].append((start, end))
    wanted = []
    for row in selected:
        row_isin = row.get("isin")
        aliases = (row.get("history_symbols") or row["symbol"]).split(" | ")
        wanted.append((row["symbol"], row["symbol"], row_isin, None, None))
        if row_isin is not None:
            for alias in sorted(set(aliases) - {row["symbol"]}):
                for start, end in intervals.get((alias, row_isin), []):
                    wanted.append((row["symbol"], alias, row_isin, start, end))
    con.executemany("INSERT INTO wanted VALUES (?,?,?,?,?)", wanted)
    target_isin = {r["symbol"]: r.get("isin") for r in selected}
    prices = defaultdict(list)
    cursor = con.execute("""SELECT DISTINCT w.target,p.symbol,p.isin,p.date,p.open,p.high,p.low,p.close,p.volume,p.source
        FROM wanted w JOIN latest_prices p
          ON p.symbol=w.symbol AND p.series='EQ' AND p.date<=?
         AND (
              w.target=w.symbol
              OR (w.isin IS NOT NULL AND (p.isin=w.isin OR p.isin IS NULL))
             )
         AND (w.valid_from IS NULL OR p.date>=w.valid_from)
         AND (w.valid_to IS NULL OR p.date<=w.valid_to)
        ORDER BY w.target,p.date,p.symbol""", [day])
    while batch := cursor.fetchmany(10000):
        for target, symbol, bar_isin, bar_day, op, high, low, close, volume, source in batch:
            prices[target].append({"symbol": symbol, "isin": bar_isin, "date": bar_day, "open": op,
                                   "high": high, "low": low, "close": close, "volume": volume,
                                   "source": source})
    for target, rows in list(prices.items()):
        if len({r["date"] for r in rows}) == len(rows):
            prices[target] = select_isin_segment(rows, target_isin.get(target), symbol=target)
    actions = defaultdict(list)
    cursor = con.execute("""SELECT DISTINCT w.target,a.ex_date,a.type,a.ratio_num,a.ratio_den,
        a.face_value_from,a.face_value_to,a.source FROM wanted w JOIN latest_actions a
        ON a.symbol=w.symbol AND a.isin=w.isin
        AND (w.valid_from IS NULL OR a.ex_date>=w.valid_from)
        AND (w.valid_to IS NULL OR a.ex_date<=w.valid_to)
        WHERE a.ex_date<=? AND a.type IN ('split','bonus','demerger','merger','rights')
        ORDER BY w.target,a.ex_date""", [day])
    for target, ex, kind, num, den, face_from, face_to, source in cursor.fetchall():
        actions[target].append({"ex_date": ex, "type": kind, "ratio_num": num,
                                "ratio_den": den, "face_value_from": face_from,
                                "face_value_to": face_to, "source": source})
    sessions = _market_sessions(con, day)
    return prices, actions, sessions


def _write_dataset(rows: list[dict], folder: Path, cfg: dict) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    temporary = folder / "analysis.tmp.csv"
    final_csv = folder / "analysis.csv"
    final_parquet = folder / "analysis.parquet"
    temp_parquet = folder / "analysis.parquet.tmp"
    with temporary.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)
    with duckdb.connect(":memory:") as con:
        con.execute("COPY (SELECT * FROM read_csv_auto(?, header=true)) TO ? (FORMAT PARQUET, COMPRESSION ZSTD)",
                    [str(temporary), str(temp_parquet)])
    temporary.replace(final_csv)
    temp_parquet.replace(final_parquet)
    marker = folder / "manifest.json.tmp"
    marker.write_text(json.dumps({"date": folder.name,
        "config_sha256": hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest(),
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "records": len(rows)}, indent=2), encoding="utf-8")
    marker.replace(folder / "manifest.json")


def build_snapshot(day: str, root: Path = ROOT, cfg: dict | None = None) -> dict:
    """Persist one completed market date; saved rankings define eligible rows when present."""
    if date.fromisoformat(day) < date(2020, 1, 1):
        raise ValueError("History begins 2020-01-01")
    cfg = cfg or load_config()
    folder = root / "data/fibonacci" / day
    if (folder / "analysis.parquet").is_file() and (folder / "manifest.json").is_file():
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        expected = hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()
        if manifest.get("config_sha256") != expected:
            raise RuntimeError(f"Fibonacci config changed for immutable {day}; use a versioned rebuild")
        return {"date": day, "status": "existing", "records": manifest["records"]}
    saved = day in available_snapshots(root)
    if saved:
        rows = load_rankings(day, root)
        selected = [r for r in rows if r.get("overall_rank") is not None]
    else:
        with duckdb.connect(str(root / "data/nifty500.duckdb"), read_only=True) as con:
            if not con.execute("SELECT 1 FROM latest_prices WHERE date=? AND series='EQ' LIMIT 1", [day]).fetchone():
                raise ValueError(f"{day} is not a completed local stock-price session")
            current = {symbol: isin for symbol, isin in con.execute(
                "SELECT symbol,isin FROM latest_prices WHERE date=? AND series='EQ'", [day]).fetchall()}
            members = [r[0] for r in con.execute("""SELECT DISTINCT symbol FROM membership
                WHERE valid_from<=? AND (valid_to IS NULL OR valid_to>?) ORDER BY symbol""",
                [day, day]).fetchall()]
            history = defaultdict(set)
            for symbol, isin, start in con.execute("""SELECT symbol,isin,valid_from FROM symbol_history
                WHERE valid_from<=?""", [day]).fetchall():
                if isin:
                    history[isin].add(symbol)
        selected = [{"symbol": symbol, "isin": current.get(symbol), "eligible": True,
                     "history_symbols": " | ".join(sorted(history.get(current.get(symbol), {symbol})))
                     if current.get(symbol) else symbol} for symbol in members]
    with duckdb.connect(str(root / "data/nifty500.duckdb"), read_only=True) as con:
        prices, actions, sessions = _snapshot_inputs(day, selected, con)
    output = []
    generated = datetime.now(timezone.utc).isoformat()
    for row in selected:
        symbol = row["symbol"]
        raw = prices.get(symbol, [])
        if len({r["date"] for r in raw}) != len(raw):
            result = {"date": day, "status": "duplicate_alias_date", "timeframes": {},
                      "confluence": [], "nearest": {}}
            quality = {"last_unresolved_action": None, "adjustment_method": None}
            adjusted = []
        else:
            adjusted, quality = _adjust(raw, actions.get(symbol, []), day)
            result = analyze(adjusted, day, cfg, sessions)
        output.append({"date": day, "symbol": symbol, "isin": row.get("isin"),
                       "status": result["status"], "last_bar_date": str(raw[-1]["date"]) if raw else None,
                       "last_unresolved_action": quality["last_unresolved_action"],
                       "gap_reset": result.get("gap_reset"),
                       "adjustment_method": quality["adjustment_method"],
                       "price_sources": " | ".join(sorted({r["source"] for r in raw if r.get("source")})),
                       "action_sources": " | ".join(sorted({a["source"] for a in actions.get(symbol, []) if a.get("source")})),
                       "generated_utc": generated,
                       "price_sha256": hashlib.sha256(json.dumps(
                           [(str(r["date"]), r["high"], r["low"], r["close"]) for r in adjusted],
                           default=str).encode()).hexdigest() if adjusted else None,
                       "analysis_json": json.dumps(result, default=str, sort_keys=True)})
    if output:
        _write_dataset(output, folder, cfg)
    return {"date": day, "status": "created", "records": len(output),
            "eligibility": "saved_ranked" if saved else "dated_membership",
            "available": sum(r["status"] == "available" for r in output)}


def build_pending(root: Path = ROOT, all_saved: bool = False) -> list[dict]:
    dates = available_snapshots(root)
    if not all_saved:
        dates = dates[:1]
    return [build_snapshot(day, root) for day in reversed(dates)]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build dated Fibonacci research from saved NIFTY 500 rankings")
    parser.add_argument("--all-saved", action="store_true", help="Backfill every saved ranking date")
    parser.add_argument("--asof", help="Build any completed local market date YYYY-MM-DD")
    args = parser.parse_args()
    result = [build_snapshot(args.asof)] if args.asof else build_pending(all_saved=args.all_saved)
    print(json.dumps(result, indent=2))

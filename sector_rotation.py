"""Dated sector-index price returns and explainable rotation, independent of UI.

Index close windows use observed, common completed sessions. No missing close is
filled. Stock sector membership is deliberately outside this index-only module.
"""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path

import duckdb

from relative_strength import relative_return

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "sector_config.json"


def load_config(path: Path = CONFIG) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def mapped_indices(path: Path = ROOT / "sector_mapping.csv") -> list[str]:
    with Path(path).open(newline="", encoding="utf-8") as handle:
        return sorted({r["sector_index"] for r in csv.DictReader(handle)
                       if r["sector_index"] and "reviewed_index_proxy" in r["mapping_status"]})


def _return(closes: list[dict], n: int, offset: int = 0) -> float | None:
    last = len(closes) - 1 - offset
    first = last - n
    if first < 0 or closes[first]["close"] <= 0 or closes[last]["close"] <= 0:
        return None
    return 100 * (closes[last]["close"] / closes[first]["close"] - 1)


def _change(current, prior):
    return current - prior if current is not None and prior is not None else None


def classify(rs_3m: float | None, acceleration: float | None, cfg: dict) -> str:
    if rs_3m is None or acceleration is None:
        return "Unavailable"
    strong = rs_3m > cfg["relative_strength_threshold_pct"]
    improving = acceleration > cfg["relative_acceleration_threshold_pct"]
    return ("Leading" if improving else "Weakening") if strong else (
        "Improving" if improving else "Lagging")


def performance(closes: list[dict], benchmark: dict, cfg: dict,
                market_positions: dict[str, int] | None = None) -> dict:
    """All inputs must already be limited to the as-of date and share dates."""
    if not closes:
        return {}
    w = cfg["windows"]
    def complete(n: int, offset: int = 0) -> bool:
        if len(closes) <= n + offset:
            return False
        if market_positions is None:
            return True
        start = str(closes[-1-n-offset]["date"])
        end = str(closes[-1-offset]["date"])
        return market_positions[end] - market_positions[start] == n
    result = {"date": str(closes[-1]["date"]),
              "one_month_pct": _return(closes, w["one_month"]) if complete(w["one_month"]) else None,
              "three_month_pct": _return(closes, w["three_months"]) if complete(w["three_months"]) else None,
              "six_month_pct": _return(closes, w["six_months"]) if complete(w["six_months"]) else None}
    n = cfg["acceleration_window"]
    rs_3m = relative_return(closes, benchmark, w["three_months"]) if complete(w["three_months"]) else None
    now = relative_return(closes, benchmark, n) if complete(n) else None
    prior = relative_return(closes, benchmark, n, n) if complete(n, n) else None
    result.update(rs_nifty50_3m_pct=rs_3m,
                  relative_acceleration_pct=_change(now, prior),
                  daily_return_pct=_return(closes, 1) if complete(1) else None,
                  weekly_return_pct=_return(closes, cfg["weekly_sessions"]) if complete(cfg["weekly_sessions"]) else None,
                  momentum_change_pct=_change(_return(closes, n) if complete(n) else None,
                                              _return(closes, n, n) if complete(n, n) else None))
    result["daily_trend"] = ("up" if result["daily_return_pct"] > 0 else "down"
                              if result["daily_return_pct"] < 0 else "flat") if result["daily_return_pct"] is not None else None
    result["weekly_trend"] = ("up" if result["weekly_return_pct"] > 0 else "down"
                               if result["weekly_return_pct"] < 0 else "flat") if result["weekly_return_pct"] is not None else None
    result["momentum_direction"] = ("improving" if result["momentum_change_pct"] > 0 else "deteriorating"
                                     if result["momentum_change_pct"] < 0 else "flat") if result["momentum_change_pct"] is not None else None
    result["quadrant"] = classify(rs_3m, result["relative_acceleration_pct"], cfg)
    if len(closes) < cfg["minimum_history_sessions"] or not complete(cfg["minimum_history_sessions"]-1):
        result["quadrant"] = "Unavailable"
    return result


def calculate_history(index_rows: list[tuple], cfg: dict, sectors: list[str]) -> list[dict]:
    """Index rows are (name, date, close); dates beyond the latest input never enter."""
    by_name = defaultdict(dict)
    for name, day, close in index_rows:
        if close is not None and close > 0:
            by_name[name][str(day)] = float(close)
    nifty = by_name.get("Nifty 50", {})
    market_positions = {day: i for i, day in enumerate(sorted(nifty))}
    results = []
    for sector in sectors:
        source = by_name.get(sector, {})
        common = sorted(set(source) & set(nifty))
        closes = []
        benchmark = {}
        for day in common:
            closes.append({"date": day, "close": source[day]})
            benchmark[day] = nifty[day]
            row = performance(closes, benchmark, cfg, market_positions)
            row["sector"] = sector
            row["matched_sessions"] = len(closes)
            results.append(row)
    by_day = defaultdict(list)
    for row in results:
        by_day[row["date"]].append(row)
    for day, rows in by_day.items():
        valid = [r for r in rows if r["quadrant"] != "Unavailable"]
        valid.sort(key=lambda r: (-r["rs_nifty50_3m_pct"], -r["three_month_pct"], r["sector"]))
        for rank, row in enumerate(valid, 1):
            row["sector_rank"] = rank
        for row in rows:
            row.setdefault("sector_rank", None)
    dates = defaultdict(list)
    for row in results:
        dates[row["sector"]].append(row)
    for rows in dates.values():
        for i, row in enumerate(rows):
            for label, offset in (("daily", 1), ("weekly", 5), ("monthly", 21)):
                previous = rows[i-offset] if i >= offset else None
                row[f"{label}_previous_quadrant"] = previous["quadrant"] if previous else None
                row[f"{label}_previous_rank"] = previous["sector_rank"] if previous else None
                row[f"{label}_rank_change"] = (
                    previous["sector_rank"] - row["sector_rank"]
                    if previous and previous["sector_rank"] is not None and row["sector_rank"] is not None else None)
    return sorted(results, key=lambda r: (r["date"], r["sector"]))


def read_history(db_path: Path = ROOT / "data/nifty500.duckdb", cfg: dict | None = None) -> list[dict]:
    cfg = cfg or load_config()
    with duckdb.connect(str(db_path), read_only=True) as con:
        rows = con.execute("SELECT index_name,date,close FROM market_indices WHERE index_name='Nifty 50' OR index_name IN (SELECT DISTINCT sector_index FROM read_csv_auto(?)) ORDER BY date,index_name", [str(ROOT / "sector_mapping.csv")]).fetchall()
    return calculate_history(rows, cfg, mapped_indices())

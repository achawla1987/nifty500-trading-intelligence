"""Read-only data access for the local discovery dashboard.

Ranking scores come from immutable daily or saved Phase 6.2 snapshots. Charts reuse the project's
adjustment and indicator functions, and never query beyond the snapshot date.
"""
from __future__ import annotations

import csv
import io
import json
from datetime import date
from pathlib import Path

import duckdb

from indicators import calculate
from multi_timeframe import adjusted_bars, adjustment_factor, completed_weekly_bars, ema_series
from relative_strength import relative_return
from build_indicators import quarantine_null_isin_actions
from stock_ranking import isin_history_bridge, select_isin_segment
from ranking_history import snapshot_dates, snapshot_file

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "nifty500.duckdb"
SNAPSHOTS = ROOT / "data" / "ranking_history"
SECTORS = ROOT / "data" / "sector_rotation"
FIBONACCI = ROOT / "data" / "fibonacci"
FACTOR_NAMES = ("trend", "relative_strength", "momentum", "accumulation", "structure_volatility")
TABLE_COLUMNS = (
    ("overall_rank", "Rank"), ("symbol", "Symbol"), ("company_name", "Company"),
    ("overall_score", "Score"), ("sector", "Sector"), ("categories", "Category"),
    ("daily_trend", "Daily trend"), ("weekly_trend", "Weekly trend"),
    ("momentum_21d_pct", "Momentum 21d %"), ("rs_nifty500_3m", "RS vs NIFTY 500 3m %"),
    ("daily_rank_change", "Day Δ"), ("weekly_rank_change", "Week Δ"),
)


def _records(cursor):
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def available_snapshots(root: Path = ROOT, universe: str = "n500") -> list[str]:
    return list(reversed(snapshot_dates(root, universe)))


def snapshot_path(day: str, root: Path = ROOT, universe: str = "n500") -> Path:
    return snapshot_file(day, root, universe)


def refresh_metadata(root: Path = ROOT) -> dict:
    base = root / "data" / "refresh"
    result = {"running": (base / "refresh.lock").exists()}
    for key, name in (("last_run", "last_run.json"), ("last_success", "last_success.json"),
                      ("coverage", "coverage.json")):
        path = base / name
        result[key] = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    for key, name in (("missing_symbols", "missing_symbols.csv"),
                      ("isin_changes", "isin_changes.csv")):
        path = base / name
        if path.is_file():
            with path.open(newline="", encoding="utf-8") as handle:
                result[key] = list(csv.DictReader(handle))
        else:
            result[key] = []
    return result


def movement_data(day: str, kind: str, root: Path = ROOT, universe: str = "n500") -> list[dict]:
    if kind not in ("daily", "weekly"):
        raise ValueError("Movement kind must be daily or weekly")
    # Check universe subfolder first, then legacy flat path (n500 only)
    history = root / "data" / "ranking_history" / day
    universe_path = history / universe / f"{kind}_movement.parquet"
    if universe_path.is_file():
        path = universe_path
    elif universe == "n500":
        legacy_path = history / f"{kind}_movement.parquet"
        if legacy_path.is_file():
            path = legacy_path
        else:
            return []
    else:
        return []
    with duckdb.connect(":memory:") as con:
        return _records(con.execute("SELECT * FROM read_parquet(?) ORDER BY symbol", [str(path)]))


def attach_movements(rows: list[dict], daily: list[dict], weekly: list[dict]) -> list[dict]:
    day = {r["symbol"]: r.get("rank_change") for r in daily}
    week = {r["symbol"]: r.get("rank_change") for r in weekly}
    return [{**r, "daily_rank_change": day.get(r["symbol"]),
             "weekly_rank_change": week.get(r["symbol"])} for r in rows]


def load_rankings(day: str, root: Path = ROOT, universe: str = "n500") -> list[dict]:
    """Return all members, including unranked rows and their quality flags."""
    path = snapshot_path(day, root, universe)
    with duckdb.connect(":memory:", read_only=False) as con:
        return _records(con.execute("SELECT * FROM read_parquet(?) ORDER BY symbol", [str(path)]))


def load_sector_snapshot(day: str, root: Path = ROOT) -> dict[str, list[dict]]:
    """Read saved sector research for the selected stock-ranking snapshot."""
    folder = root / "data" / "sector_rotation" / "snapshots" / day
    result = {}
    with duckdb.connect(":memory:") as con:
        for key in ("sector_rotation", "sector_leaders", "sector_highlights", "emerging_leaders"):
            path = folder / f"{key}.parquet"
            result[key] = (_records(con.execute("SELECT * FROM read_parquet(?)", [str(path)]))
                           if path.is_file() else [])
    return result


def load_sector_history(sector: str, day: str, root: Path = ROOT) -> list[dict]:
    """Stored index-only rotation observations, capped at the selected date."""
    files = sorted((root / "data" / "sector_rotation" / "history").glob("through_*.parquet"))
    if not files:
        return []
    with duckdb.connect(":memory:") as con:
        return _records(con.execute("""SELECT date,sector_rank,quadrant,rs_nifty50_3m_pct,
            relative_acceleration_pct,daily_previous_quadrant FROM read_parquet(?) WHERE sector=? AND date<=?
            ORDER BY date DESC LIMIT 63""", [[str(p) for p in files], sector, day]))[::-1]


def load_fibonacci_snapshot(symbol: str, day: str, root: Path = ROOT) -> dict | None:
    """Read one immutable Fibonacci row; never fall through to a newer date."""
    path = root / "data" / "fibonacci" / day / "analysis.parquet"
    if not path.is_file():
        return None
    with duckdb.connect(":memory:") as con:
        row = con.execute("SELECT analysis_json,last_unresolved_action,gap_reset FROM read_parquet(?) WHERE symbol=? AND date=?",
                          [str(path), symbol, day]).fetchone()
    if row is None:
        return None
    result = json.loads(row[0])
    result["last_unresolved_action"] = row[1]
    result["gap_reset"] = row[2]
    return result


def ranked_only(rows: list[dict]) -> list[dict]:
    return sorted((r for r in rows if r.get("overall_rank") is not None and
                   r.get("overall_score") is not None),
                  key=lambda r: (int(r["overall_rank"]), r["symbol"]))


def filter_rankings(rows: list[dict], search: str = "", sectors=(), categories=(),
                    trends=(), sort_by: str = "Rank") -> list[dict]:
    """Filter saved scores; unavailable sort values remain at the bottom."""
    query = search.strip().casefold()
    selected = [r for r in ranked_only(rows)
                if (not query or query in r["symbol"].casefold() or
                    query in (r.get("company_name") or "").casefold())
                and (not sectors or (r.get("sector") or "Unclassified") in sectors)
                and (not categories or any(c in (r.get("categories") or "").split(" | ") for c in categories))
                and (not trends or r.get("daily_trend") in trends)]
    fields = {"Rank": "overall_rank", "Score": "overall_score",
              "Momentum 21d": "momentum_21d_pct",
              "Relative strength 3m": "rs_nifty500_3m"}
    field = fields.get(sort_by, "overall_rank")
    if field == "overall_rank":
        return selected
    return sorted(selected, key=lambda r: (r.get(field) is None,
                                          -(r.get(field) or 0), r["symbol"]))


def table_rows(rows: list[dict]) -> list[dict]:
    def display(value):
        return round(value, 2) if isinstance(value, float) else value
    return [{label: display(r.get(field)) for field, label in TABLE_COLUMNS} for r in rows]


def csv_bytes(rows: list[dict]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=[label for _, label in TABLE_COLUMNS])
    writer.writeheader()
    writer.writerows(table_rows(rows))
    return output.getvalue().encode("utf-8-sig")


def freshness(day: str, db_path: Path = DB) -> dict:
    """Keep ranking, stock, indicator, delivery and index dates separate."""
    with duckdb.connect(str(db_path), read_only=True) as con:
        result = {"ranking": day}
        for name, sql in (
            ("stock_ohlcv", "SELECT max(date) FROM latest_prices"),
            ("indicators", "SELECT max(date) FROM indicator_history"),
            ("delivery", "SELECT max(date) FROM latest_delivery"),
            ("corporate_actions", "SELECT max(ex_date) FROM latest_actions"),
        ):
            result[name] = con.execute(sql).fetchone()[0]
        for name in ("Nifty 50", "Nifty 500"):
            result[name.lower().replace(" ", "_")] = con.execute(
                "SELECT max(date) FROM market_indices WHERE index_name=?", [name]
            ).fetchone()[0]
    result["ranking_is_latest_stock_date"] = str(result["stock_ohlcv"]) == day and str(result["indicators"]) == day
    return result


def universe_coverage(rows: list[dict], universe_mode: str, db_path: Path = DB) -> dict:
    """Return coverage stats for the loaded ranking rows against the live database."""
    if not rows:
        return {"eligible_symbols": 0, "ranked_symbols": 0, "unranked_count": 0,
                "unranked_reasons": {}, "membership_verified": 0, "membership_unverified": 0,
                "isin_available": 0, "isin_unavailable": 0}
    ranked = [r for r in rows if r.get("overall_rank") is not None and r.get("overall_score") is not None]
    unranked = [r for r in rows if r not in ranked]
    day = rows[0].get("date", "")
    unranked_reasons: dict[str, int] = {}
    for r in unranked:
        reason = r.get("unranked_reason") or r.get("quality_flags") or "unavailable"
        # Use only the first reason token for grouping
        reason_key = str(reason).split(";")[0].split("|")[0].strip() or "unavailable"
        unranked_reasons[reason_key] = unranked_reasons.get(reason_key, 0) + 1
    with duckdb.connect(str(db_path), read_only=True) as con:
        eligible = con.execute(
            "SELECT count(DISTINCT symbol) FROM latest_prices WHERE series='EQ'"
        ).fetchone()[0]
        isin_available = con.execute(
            "SELECT count(DISTINCT symbol) FROM latest_prices WHERE series='EQ' AND isin IS NOT NULL AND trim(isin)<>''"
        ).fetchone()[0]
        isin_unavailable = eligible - isin_available
        # Count membership-verified symbols that are in this snapshot
        symbols_in_snapshot = tuple(r["symbol"] for r in rows)
        if symbols_in_snapshot:
            placeholders = ",".join("?" for _ in symbols_in_snapshot)
            member_count = con.execute(
                f"SELECT count(DISTINCT symbol) FROM membership WHERE symbol IN ({placeholders}) "
                f"AND valid_from<=? AND (valid_to IS NULL OR valid_to>?)",
                [*symbols_in_snapshot, day, day]
            ).fetchone()[0]
        else:
            member_count = 0
    return {
        "eligible_symbols": eligible,
        "ranked_symbols": len(ranked),
        "unranked_count": len(unranked),
        "unranked_reasons": unranked_reasons,
        "membership_verified": member_count,
        "membership_unverified": len(rows) - member_count,
        "isin_available": isin_available,
        "isin_unavailable": isin_unavailable,
    }


def survivorship_warning(universe_mode: str, selected_day: str, earliest_raw_date: str) -> str | None:
    """Return a warning string for all-NSE historical snapshots, or None."""
    if universe_mode != "anse":
        return None
    if selected_day < earliest_raw_date:
        return (f"All NSE historical snapshot for {selected_day}: delisted stocks are absent from "
                f"current TejHQ data (earliest coverage: {earliest_raw_date}). "
                f"Results include only currently listed equities — survivorship bias risk.")
    return (f"All NSE snapshot for {selected_day}: delisted stocks absent from current data. "
            f"Results cover currently listed equities only — survivorship bias risk.")


def _actions(con, symbols: list[str], day: str) -> list[dict]:
    if not symbols:
        return []
    placeholders = ",".join("?" for _ in symbols)
    return _records(con.execute(f"""SELECT symbol,isin,ex_date,type,ratio_num,ratio_den,
        face_value_from,face_value_to FROM latest_actions
        WHERE symbol IN ({placeholders}) AND ex_date<=?
          AND type IN ('split','bonus','demerger','merger','rights')
        ORDER BY ex_date""", [*symbols, day]))


def filter_chart_inputs(raw: list[dict], actions: list[dict], active_isin: str | None,
                        symbol: str | None = None) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """Apply the shared ISIN segment and NULL-ISIN corporate-action quarantine policy."""
    review: list[dict] = []
    clean_raw = select_isin_segment(raw, active_isin, symbol=symbol, review_flags=review)
    quarantine: list[dict] = []
    valid_actions = quarantine_null_isin_actions(actions, symbol=symbol, quarantine_log=quarantine)
    clean_actions = [a for a in valid_actions if a.get("isin") == active_isin]
    return clean_raw, clean_actions, review, quarantine


def stock_detail(symbol: str, day: str, ranking: dict, db_path: Path = DB) -> dict:
    """Build chart series from saved bars, using existing adjustment formulas."""
    if symbol != ranking.get("symbol") or day != str(ranking.get("date")):
        raise ValueError("Stock and date must match the saved ranking row")
    with duckdb.connect(str(db_path), read_only=True) as con:
        raw = _records(con.execute("""SELECT p.date,p.isin,p.open,p.high,p.low,p.close,p.volume,
            d.delivery_pct,p.source FROM latest_prices p
            LEFT JOIN latest_delivery d ON d.symbol=p.symbol AND d.date=p.date AND d.series=p.series
            WHERE p.symbol=? AND p.series='EQ' AND p.date<=?
            ORDER BY p.date""", [symbol, day]))
        aliases = [symbol]
        bridge_review: list[dict] = []
        if " | " in (ranking.get("history_symbols") or ""):
            bridged, linked = isin_history_bridge(con, ranking.get("isin"), symbol, day, review_flags=bridge_review)
            if bridged and linked:
                raw, aliases = bridged, linked
        actions = _actions(con, aliases, day)
        benchmark_names = ["Nifty 50"]
        if ranking.get("sector_index"):
            benchmark_names.append(ranking["sector_index"])
        placeholders = ",".join("?" for _ in benchmark_names)
        benchmarks = {name: {} for name in benchmark_names}
        for name, bar_day, close in con.execute(f"""SELECT index_name,date,close FROM market_indices
            WHERE index_name IN ({placeholders}) AND date<=? ORDER BY date""",
            [*benchmark_names, day]).fetchall():
            benchmarks[name][bar_day] = close

    active_isin = ranking.get("isin")
    if active_isin is None:
        return {"daily": [], "weekly": [], "relative_strength": [],
                "warnings": ["Current stock row lacks ISIN; chart bars cannot be verified"]}
    raw, actions, chart_review, chart_quarantine = filter_chart_inputs(raw, actions, active_isin, symbol=symbol)
    if bridge_review:
        chart_review = bridge_review + chart_review
    if not raw or raw[-1]["date"] != date.fromisoformat(day):
        return {"daily": [], "weekly": [], "relative_strength": [], "warnings": ["No current EQ chart bar"]}
    last_bad = max((a["ex_date"] for a in actions if adjustment_factor(a) is None), default=None)
    if last_bad:
        raw = [r for r in raw if r["date"] >= last_bad]
        actions = [a for a in actions if a["ex_date"] > last_bad]
    adjusted, unknown = adjusted_bars(raw, actions)
    if unknown:
        raise ValueError("Chart history contains an unresolved corporate action")
    inputs = [(r["date"], r["open"], r["high"], r["low"], r["close"],
               r["volume"], r.get("delivery_pct")) for r in adjusted]
    indicator_rows = list(calculate(inputs))
    daily = [{**bar, "ema20": ind["ema20"], "ema50": ind["ema50"],
              "ema200": ind["ema200"], "rsi14": ind["rsi14"]}
             for bar, ind in zip(adjusted, indicator_rows)]
    weekly = completed_weekly_bars(adjusted, date.fromisoformat(day))
    for period in (10, 20, 40):
        for bar, value in zip(weekly, ema_series([r["close"] for r in weekly], period)):
            bar[f"ema{period}"] = value
    relative = []
    for index in range(63, len(adjusted)):
        window = adjusted[index-63:index+1]
        relative.append({"date": adjusted[index]["date"],
                         "nifty50": relative_return(window, benchmarks["Nifty 50"], 63),
                         "sector": (relative_return(window, benchmarks[ranking["sector_index"]], 63)
                                    if ranking.get("sector_index") else None)})
    warnings = []
    if last_bad:
        warnings.append(f"Chart starts on {last_bad} after an unresolved corporate action; earlier prices are not compared")
    if any(r.get("delivery_pct") is None for r in daily[-252:]):
        warnings.append("Delivery percentage is unavailable for some displayed sessions")
    if ranking.get("sector_index") is None:
        warnings.append("No reviewed sector-index proxy for this industry")
    null_bars = sum(1 for f in chart_review if f["reason"] == "excluded_null_isin_bar")
    if null_bars:
        warnings.append(f"Excluded {null_bars} NULL-ISIN chart bars; review required")
    if any(f["record_type"] == "gap_reset" for f in chart_review):
        warnings.append("Chart history reset across a NULL-ISIN identity gap")
    if chart_quarantine:
        warnings.append(f"Quarantined {len(chart_quarantine)} NULL-ISIN corporate actions (not applied to chart)")
    if ranking.get("quality_flags"):
        warnings.append(str(ranking["quality_flags"]))
    return {"daily": daily, "weekly": weekly, "relative_strength": relative,
            "warnings": warnings, "sector_index": ranking.get("sector_index"),
            "last_unresolved_action": last_bad}

"""Read-only production versus Phase 9.3 staging comparisons."""
from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path

import duckdb

from phase93_migration import (ROOT, STAGE, analysis_connection, csv_rows,
                               fibonacci_dates, old_ranking_file, ranking_dates)

INDICATORS = ["ema20", "ema50", "ema200", "rsi14", "atr14", "nr4", "nr7",
              "adr5", "adr10", "adr20", "bb_width", "relative_volume",
              "delivery_pct", "delivery_trend", "unresolved_action", "history_count"]
FACTORS = ["factor_trend", "factor_relative_strength", "factor_momentum",
           "factor_accumulation", "factor_structure_volatility"]


def indicator_comparison() -> dict:
    con = analysis_connection(with_indicators=True)
    checks = [f"sum(CASE WHEN o.{field} IS DISTINCT FROM n.{field} THEN 1 ELSE 0 END) AS {field}"
              for field in INDICATORS]
    checks.append("count(*) AS joined_rows")
    sql = ("SELECT o.symbol," + ",".join(checks) + " FROM prod.indicator_history o "
           "JOIN indicator_history n ON o.symbol=n.symbol AND o.date=n.date "
           "GROUP BY o.symbol ORDER BY o.symbol")
    cur = con.execute(sql)
    names = [d[0] for d in cur.description]
    rows = [dict(zip(names, row)) for row in cur.fetchall()]
    csv_rows(STAGE / "comparisons/indicator_by_symbol.csv", names, rows)
    old_count = con.execute("SELECT count(*) FROM prod.indicator_history").fetchone()[0]
    new_count = con.execute("SELECT count(*) FROM indicator_history").fetchone()[0]
    joined = sum(r["joined_rows"] for r in rows)
    invalid = con.execute("""SELECT count(*) FROM prod.latest_prices WHERE series='EQ'
        AND (open IS NULL OR high IS NULL OR low IS NULL OR close IS NULL OR volume IS NULL
             OR open<=0 OR high<=0 OR low<=0 OR close<=0 OR volume<0
             OR high<greatest(open,low,close) OR low>least(open,high,close))""").fetchone()[0]
    dup = con.execute("""SELECT count(*) FROM (SELECT symbol,date,count(*) c FROM indicator_history
        GROUP BY symbol,date HAVING c>1)""").fetchone()[0]
    future = con.execute("""SELECT count(*) FROM indicator_history i WHERE NOT EXISTS
        (SELECT 1 FROM prod.latest_prices p WHERE p.symbol=i.symbol AND p.date=i.date AND p.series='EQ')""").fetchone()[0]
    # A genuine ISIN transition must restart the complete indicator state.
    reset_rows = con.execute("""WITH bars AS (
        SELECT p.symbol,p.date,p.isin,lag(p.isin) OVER(PARTITION BY p.symbol ORDER BY p.date) prior
        FROM prod.latest_prices p JOIN (SELECT DISTINCT symbol FROM prod.membership) m USING(symbol)
        WHERE p.series='EQ')
        SELECT count(*),sum(CASE WHEN i.history_count=1 THEN 1 ELSE 0 END)
        FROM bars b JOIN indicator_history i ON b.symbol=i.symbol AND b.date=i.date
        WHERE b.prior IS NOT NULL AND b.prior IS DISTINCT FROM b.isin""").fetchone()
    con.close()
    totals = {field: sum(r[field] or 0 for r in rows) for field in INDICATORS}
    changed = [r for r in rows if any(r[field] for field in INDICATORS)]
    return {"old_rows": old_count, "new_rows": new_count, "joined_rows": joined,
            "changed_symbols": len(changed), "field_changed_rows": totals,
            "invalid_source_ohlcv": invalid, "duplicate_staged_symbol_dates": dup,
            "staged_dates_without_price": future, "identity_reset_rows": reset_rows[0],
            "identity_resets_with_history_count_one": reset_rows[1]}


def _parquet_rows(con, path: Path) -> dict[str, dict]:
    cur = con.execute("SELECT * FROM read_parquet(?)", [str(path)])
    cols = [x[0] for x in cur.description]
    return {r[cols.index("symbol")]: dict(zip(cols, r)) for r in cur.fetchall()}


def ranking_comparison() -> dict:
    summary = []
    detail = []
    latest = ranking_dates()[-1]
    nine = {"ANGELONE", "BRITANNIA", "GRASIM", "KOTAKBANK", "M&MFIN",
            "MCX", "NUVAMA", "TDPOWERSYS", "TVSMOTOR"}
    investigations = []
    with duckdb.connect(":memory:") as con:
        for day in ranking_dates():
            old = _parquet_rows(con, old_ranking_file(day))
            new = _parquet_rows(con, STAGE / "rankings" / day / "all_stocks.parquet")
            old_top = {s for s, r in old.items() if r.get("overall_rank") and r["overall_rank"] <= 20}
            new_top = {s for s, r in new.items() if r.get("overall_rank") and r["overall_rank"] <= 20}
            lost = gained = rank_changed = score_changed = factor_changed = 0
            for symbol in sorted(set(old) | set(new)):
                o, n = old.get(symbol, {}), new.get(symbol, {})
                old_rank, new_rank = o.get("overall_rank"), n.get("overall_rank")
                old_score, new_score = o.get("overall_score"), n.get("overall_score")
                factors = [f for f in FACTORS if o.get(f) != n.get(f)]
                if old_rank and not new_rank:
                    lost += 1
                if new_rank and not old_rank:
                    gained += 1
                if old_rank != new_rank:
                    rank_changed += 1
                if old_score != new_score:
                    score_changed += 1
                if factors:
                    factor_changed += 1
                if old_rank != new_rank or old_score != new_score or factors:
                    detail.append({"date": day, "symbol": symbol, "old_rank": old_rank,
                                   "new_rank": new_rank, "rank_delta": old_rank - new_rank if old_rank and new_rank else None,
                                   "old_score": old_score, "new_score": new_score,
                                   "changed_factors": " | ".join(factors),
                                   "old_quality": o.get("quality_flags"),
                                   "new_quality": n.get("quality_flags"),
                                   "new_unranked_reason": n.get("unranked_reason")})
                if day == latest and symbol in nine:
                    investigations.append({"symbol": symbol, "old_rank": old_rank,
                                           "new_rank": new_rank, "old_score": old_score,
                                           "new_score": new_score,
                                           "old_clean_sessions": o.get("clean_sessions"),
                                           "new_clean_sessions": n.get("clean_sessions"),
                                           "old_indicator_basis": o.get("indicator_basis"),
                                           "new_indicator_basis": n.get("indicator_basis"),
                                           "new_unranked_reason": n.get("unranked_reason"),
                                           "new_quality_flags": n.get("quality_flags")})
            summary.append({"date": day, "old_ranked": sum(bool(r.get("overall_rank")) for r in old.values()),
                            "new_ranked": sum(bool(r.get("overall_rank")) for r in new.values()),
                            "lost_eligibility": lost, "gained_eligibility": gained,
                            "rank_changed": rank_changed, "score_changed": score_changed,
                            "factor_changed": factor_changed,
                            "top20_entrants": " | ".join(sorted(new_top - old_top)),
                            "top20_exits": " | ".join(sorted(old_top - new_top)),
                            "top20_common": len(old_top & new_top)})
    csv_rows(STAGE / "comparisons/ranking_by_date.csv", list(summary[0]), summary)
    csv_rows(STAGE / "comparisons/ranking_changes.csv", list(detail[0]), detail)
    csv_rows(STAGE / "comparisons/nine_stock_investigation.csv", list(investigations[0]), investigations)
    return {"dates": len(summary), "latest": summary[-1],
            "total_lost_eligibility_events": sum(x["lost_eligibility"] for x in summary),
            "total_rank_changed_events": sum(x["rank_changed"] for x in summary)}


def _fib_features(raw: str) -> dict:
    value = json.loads(raw)
    anchors = []
    confirmation = []
    retracement = []
    extension = []
    for timeframe, horizons in value.get("timeframes", {}).items():
        for label, item in horizons.items():
            high, low = item.get("high") or {}, item.get("low") or {}
            anchors.append((timeframe, label, item.get("direction"),
                            high.get("pivot_date"), high.get("price"),
                            low.get("pivot_date"), low.get("price")))
            confirmation.append((timeframe, label,
                                 high.get("confirmation_date"), high.get("available_date"),
                                 low.get("confirmation_date"), low.get("available_date")))
            retracement.append((timeframe, label,
                                [level for level in item.get("levels", []) if level.get("kind") == "retracement"]))
            extension.append((timeframe, label,
                              [level for level in item.get("levels", []) if level.get("kind") == "extension"]))
    return {"anchors": anchors, "confirmation": confirmation,
            "retracement": retracement, "extension": extension, "nearest": value.get("nearest"),
            "confluence": value.get("confluence"), "status": value.get("status")}


def fibonacci_comparison() -> dict:
    rows = []
    totals = Counter()
    with duckdb.connect(":memory:") as con:
        for day in fibonacci_dates():
            old = _parquet_rows(con, ROOT / "data/fibonacci" / day / "analysis.parquet")
            new = _parquet_rows(con, STAGE / "fibonacci" / day / "analysis.parquet")
            for symbol in sorted(set(old) | set(new)):
                o, n = old.get(symbol), new.get(symbol)
                if o is None or n is None:
                    change = {"date": day, "symbol": symbol, "universe_change": "new" if o is None else "removed"}
                    rows.append(change)
                    totals[change["universe_change"]] += 1
                    continue
                a, b = _fib_features(o["analysis_json"]), _fib_features(n["analysis_json"])
                change = {"date": day, "symbol": symbol, "universe_change": "",
                          "swing_anchors_changed": a["anchors"] != b["anchors"],
                          "pivot_confirmation_changed": a["confirmation"] != b["confirmation"],
                          "retracement_changed": a["retracement"] != b["retracement"],
                          "extension_changed": a["extension"] != b["extension"],
                          "nearest_changed": a["nearest"] != b["nearest"],
                          "confluence_changed": a["confluence"] != b["confluence"],
                          "status_changed": a["status"] != b["status"],
                          "adjusted_price_sha_changed": o.get("price_sha256") != n.get("price_sha256")}
                if any(change[key] for key in change if key.endswith("_changed")):
                    rows.append(change)
                    for key, value in change.items():
                        if key.endswith("_changed") and value:
                            totals[key] += 1
    fields = ["date", "symbol", "universe_change", "swing_anchors_changed",
              "pivot_confirmation_changed", "retracement_changed", "extension_changed",
              "nearest_changed", "confluence_changed",
              "status_changed", "adjusted_price_sha_changed"]
    csv_rows(STAGE / "comparisons/fibonacci_changes.csv", fields, rows)
    return {"snapshots": len(fibonacci_dates()), "changed_stock_snapshots": len(rows),
            "categories": dict(totals)}


def main() -> None:
    result = {"indicators": indicator_comparison(),
              "rankings": ranking_comparison(),
              "fibonacci": fibonacci_comparison()}
    (STAGE / "comparisons").mkdir(parents=True, exist_ok=True)
    (STAGE / "comparisons/summary.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()

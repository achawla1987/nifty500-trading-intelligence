"""Staging-only Phase 9.3 migration. Never points writers at production data.

Run phases in order: indicators, compare_indicators, rankings, fibonacci, compare.
All source DuckDB connections are read-only or attached READ_ONLY to an in-memory DB.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import tempfile
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

import duckdb

from build_indicators import (FIELDS, QUARANTINE_FIELDS, REVIEW_FIELDS,
                              calculate_by_isin)
from fibonacci_engine import (_adjust, _snapshot_inputs, _write_dataset, analyze,
                              load_config)
from ranking_history import _write_movement, comparison_dates, movement_rows
from stock_ranking import rank_stocks, write_outputs

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data/nifty500.duckdb"
STAGE = ROOT / "data/phase93_staging"
POLICY = "phase93-exact-isin-v1"
SOURCE_VIEWS = ("latest_prices", "latest_delivery", "latest_actions", "membership",
                "symbol_history", "market_indices", "industry_snapshots")


def atomic_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, default=str), encoding="utf-8")
    tmp.replace(path)


def load_json(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def csv_rows(path: Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(path)


def file_sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def source_connection():
    return duckdb.connect(str(DB), read_only=True)


def analysis_connection(with_indicators: bool = False):
    """In-memory views over immutable production sources and staged indicators."""
    con = duckdb.connect(":memory:")
    escaped = DB.as_posix().replace("'", "''")
    con.execute(f"ATTACH '{escaped}' AS prod (READ_ONLY)")
    for name in SOURCE_VIEWS:
        con.execute(f"CREATE VIEW {name} AS SELECT * FROM prod.{name}")
    if with_indicators:
        pattern = (STAGE / "indicators" / "*.parquet").as_posix().replace("'", "''")
        con.execute(f"""CREATE VIEW indicator_history AS
            SELECT regexp_extract(filename, '([^/\\\\]+)\\.parquet$', 1) AS symbol,
                   * EXCLUDE(filename)
            FROM read_parquet('{pattern}', filename=true)""")
    return con


def indicator_phase() -> None:
    out = STAGE / "indicators"
    out.mkdir(parents=True, exist_ok=True)
    audit_dir = STAGE / "audit" / "by_symbol"
    audit_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = STAGE / "indicator_manifest.json"
    manifest = load_json(manifest_path, {"policy": POLICY, "symbols": {}})
    if manifest.get("policy") != POLICY:
        raise RuntimeError("Staging manifest policy mismatch")
    status = manifest["symbols"]
    writer_db = duckdb.connect(":memory:")
    with source_connection() as con:
        symbols = [r[0] for r in con.execute("SELECT DISTINCT symbol FROM membership ORDER BY symbol").fetchall()]
        for index, symbol in enumerate(symbols, 1):
            rows = con.execute("""SELECT p.date,p.open,p.high,p.low,p.close,p.volume,
                d.delivery_pct,p.isin FROM latest_prices p LEFT JOIN latest_delivery d
                ON p.date=d.date AND p.symbol=d.symbol AND p.series=d.series
                WHERE p.symbol=? AND p.series='EQ' ORDER BY p.date""", [symbol]).fetchall()
            if not rows:
                status[symbol] = {"status": "no_price_history", "rows": 0}
                atomic_json(manifest_path, manifest)
                continue
            actions = con.execute("""SELECT ex_date,type,ratio_num,ratio_den,
                face_value_from,face_value_to,isin FROM latest_actions WHERE symbol=?
                AND type IN ('split','bonus','demerger','merger','rights')
                ORDER BY ex_date""", [symbol]).fetchall()
            digest = hashlib.sha256(repr((POLICY, rows, actions)).encode()).hexdigest()
            target = out / (symbol.replace("/", "_").replace("\\", "_") + ".parquet")
            audit_path = audit_dir / (target.stem + ".json")
            prior = status.get(symbol, {})
            if (prior.get("status") == "complete" and prior.get("source_digest") == digest
                    and target.is_file() and audit_path.is_file()
                    and prior.get("sha256") == file_sha(target)):
                continue
            reviews: list[dict] = []
            quarantined: list[dict] = []
            tmp_csv = out / (target.stem + ".csv.tmp")
            tmp_parquet = out / (target.stem + ".parquet.tmp")
            count = 0
            with tmp_csv.open("w", newline="", encoding="utf-8") as handle:
                csv_writer = csv.DictWriter(handle, fieldnames=FIELDS)
                csv_writer.writeheader()
                for item in calculate_by_isin(rows, actions, review_flags=reviews,
                                              quarantine_log=quarantined, symbol=symbol):
                    csv_writer.writerow(item)
                    count += 1
            columns = ["CAST(date AS DATE) date"]
            for field in FIELDS[1:]:
                kind = ("BOOLEAN" if field in ("nr4", "nr7", "bb_squeeze",
                                                "volume_expansion", "unresolved_action")
                        else "INTEGER" if field == "history_count" else "DOUBLE")
                columns.append(f"TRY_CAST(NULLIF({field},'') AS {kind}) {field}")
            src = tmp_csv.as_posix().replace("'", "''")
            dst = tmp_parquet.as_posix().replace("'", "''")
            writer_db.execute(f"COPY (SELECT {','.join(columns)} FROM read_csv('{src}',header=true,all_varchar=true)) TO '{dst}' (FORMAT PARQUET,COMPRESSION ZSTD)")
            tmp_parquet.replace(target)
            tmp_csv.unlink()
            atomic_json(audit_path, {"symbol": symbol, "review": reviews,
                                     "quarantined_actions": quarantined})
            status[symbol] = {"status": "complete", "rows": count,
                              "source_digest": digest, "sha256": file_sha(target),
                              "review_count": len(reviews),
                              "quarantine_count": len(quarantined)}
            atomic_json(manifest_path, manifest)
            if index % 50 == 0:
                print(f"indicators {index}/{len(symbols)}", flush=True)
    writer_db.close()
    reviews = []
    quarantined = []
    for symbol in symbols:
        target = audit_dir / (symbol.replace("/", "_").replace("\\", "_") + ".json")
        if target.is_file():
            record = load_json(target, {})
            reviews.extend(record.get("review", []))
            quarantined.extend(record.get("quarantined_actions", []))
    csv_rows(STAGE / "audit/ambiguous_isin_review.csv", REVIEW_FIELDS, reviews)
    csv_rows(STAGE / "audit/quarantined_corporate_actions.csv", QUARANTINE_FIELDS, quarantined)
    csv_rows(STAGE / "audit/missing_history.csv", ["symbol", "status"],
             [{"symbol": s, "status": v["status"]} for s, v in status.items()
              if v["status"] == "no_price_history"])
    csv_rows(STAGE / "audit/per_symbol_status.csv",
             ["symbol", "status", "rows", "sha256", "review_count", "quarantine_count"],
             [{"symbol": s, **v} for s, v in sorted(status.items())])
    with source_connection() as con:
        transitions = con.execute("""WITH prices AS (
            SELECT p.symbol,p.date,p.isin,
                   lag(p.isin) OVER(PARTITION BY p.symbol ORDER BY p.date) prior_isin
            FROM latest_prices p JOIN (SELECT DISTINCT symbol FROM membership) m USING(symbol)
            WHERE p.series='EQ')
            SELECT symbol,date,prior_isin,isin FROM prices
            WHERE prior_isin IS NOT NULL AND isin IS DISTINCT FROM prior_isin
            ORDER BY symbol,date""").fetchall()
    csv_rows(STAGE / "audit/identity_transitions.csv",
             ["symbol", "reset_date", "prior_isin", "new_isin"],
             [{"symbol": s, "reset_date": d, "prior_isin": old, "new_isin": new}
              for s, d, old, new in transitions])
    print("indicator complete", sum(v["status"] == "complete" for v in status.values()))


def ranking_dates() -> list[str]:
    folders = [p.parent.name for p in (ROOT / "data/ranking_history").glob("????-??-??/all_stocks.parquet")]
    folders += [p.parent.name for p in (ROOT / "data/rankings_phase62").glob("????-??-??/all_stocks.parquet")]
    return sorted(set(folders))


def old_ranking_file(day: str) -> Path:
    for name in ("ranking_history", "rankings_phase62"):
        path = ROOT / "data" / name / day / "all_stocks.parquet"
        if path.is_file():
            return path
    raise FileNotFoundError(day)


def ranking_phase() -> None:
    dates = ranking_dates()
    base = STAGE / "rankings"
    base.mkdir(parents=True, exist_ok=True)
    cfg = load_json(ROOT / "ranking_config.json", {})
    manifest_path = STAGE / "ranking_manifest.json"
    manifest = load_json(manifest_path, {"policy": POLICY, "dates": {}})
    for index, day in enumerate(dates, 1):
        final = base / day
        if manifest["dates"].get(day) == "complete" and (final / "all_stocks.parquet").is_file():
            continue
        if final.exists():
            raise RuntimeError(f"Incomplete staging ranking folder requires review: {final}")
        with analysis_connection(with_indicators=True) as con:
            audit = []
            rows = rank_stocks(day, con, cfg, quarantine_log=audit)
        tmp = Path(tempfile.mkdtemp(prefix="rank-", dir=base))
        write_outputs(rows, tmp, cfg)
        csv_rows(tmp / "quarantined_corporate_actions.csv", QUARANTINE_FIELDS, audit)
        tmp.replace(final)
        manifest["dates"][day] = "complete"
        atomic_json(manifest_path, manifest)
        print(f"rankings {index}/{len(dates)} {day}", flush=True)
    # Movement uses only freshly staged ranking snapshots; never mutates old ones.
    movement_base = STAGE / "movement"
    movement_base.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(":memory:") as con:
        saved = {}
        for day in dates:
            rows = con.execute("SELECT symbol,overall_rank,overall_score FROM read_parquet(?)",
                               [str(base / day / "all_stocks.parquet")]).fetchall()
            saved[day] = {s: {"rank": r, "score": v} for s, r, v in rows}
        for day in dates:
            prior, week = comparison_dates(day, [d for d in dates if d < day])
            current = saved[day]
            daily = movement_rows(current, saved.get(prior, {}), day, prior, "previous_session")
            weekly = movement_rows(current, saved.get(week, {}), day, week,
                                   "previous_week", saved.get(week) if week else None)
            folder = movement_base / day
            folder.mkdir(parents=True, exist_ok=True)
            _write_movement(folder, "daily_movement", daily)
            _write_movement(folder, "weekly_movement", weekly)
    print("ranking complete", len(dates))


def fibonacci_dates() -> list[str]:
    """Saved dates containing a ranked stock after a quarantined relevant action."""
    with source_connection() as source:
        events = [(symbol, str(ex_date)) for symbol, ex_date in source.execute("""
            SELECT a.symbol,a.ex_date FROM latest_actions a
            JOIN (SELECT DISTINCT symbol FROM membership) m USING(symbol)
            WHERE a.isin IS NULL AND a.type IN ('split','bonus','demerger','merger','rights')
            ORDER BY a.symbol,a.ex_date""").fetchall()]
    dates = []
    with duckdb.connect(":memory:") as con:
        for path in (ROOT / "data/fibonacci").glob("????-??-??/analysis.parquet"):
            day = path.parent.name
            if any(day >= when and con.execute("SELECT 1 FROM read_parquet(?) WHERE symbol=? LIMIT 1",
                                               [str(path), symbol]).fetchone()
                   for symbol, when in events):
                dates.append(day)
    return sorted(dates)


def fibonacci_phase() -> None:
    dates = fibonacci_dates()
    cfg = load_config()
    base = STAGE / "fibonacci"
    base.mkdir(parents=True, exist_ok=True)
    manifest_path = STAGE / "fibonacci_manifest.json"
    manifest = load_json(manifest_path, {"policy": POLICY, "dates": {}})
    for index, day in enumerate(dates, 1):
        final = base / day
        if manifest["dates"].get(day) == "complete" and (final / "analysis.parquet").is_file():
            continue
        if final.exists():
            raise RuntimeError(f"Incomplete staging Fibonacci folder requires review: {final}")
        # Use staged rankings to evaluate the migrated universe. Comparisons use
        # common symbols only and separately report additions/removals.
        with duckdb.connect(":memory:") as con:
            cur = con.execute("SELECT * FROM read_parquet(?)",
                              [str(STAGE / "rankings" / day / "all_stocks.parquet")])
            cols = [x[0] for x in cur.description]
            selected = [dict(zip(cols, row)) for row in cur.fetchall()
                        if row[cols.index("overall_rank")] is not None]
        with analysis_connection() as con:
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
                           "status": result["status"],
                           "last_bar_date": str(raw[-1]["date"]) if raw else None,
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
        tmp = Path(tempfile.mkdtemp(prefix="fib-", dir=base))
        _write_dataset(output, tmp, cfg)
        tmp.replace(final)
        manifest["dates"][day] = "complete"
        atomic_json(manifest_path, manifest)
        print(f"fibonacci {index}/{len(dates)} {day}", flush=True)
    print("fibonacci complete", len(dates))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("indicators", "rankings", "fibonacci"))
    args = parser.parse_args()
    STAGE.mkdir(parents=True, exist_ok=True)
    if args.phase == "indicators":
        indicator_phase()
    elif args.phase == "rankings":
        ranking_phase()
    else:
        fibonacci_phase()


if __name__ == "__main__":
    main()

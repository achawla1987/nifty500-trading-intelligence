"""Resumable public historical NSE data import and DuckDB validation."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import requests
from import_daily_supplements import ensure_views as ensure_supplement_views

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw"
DB = ROOT / "data" / "nifty500.duckdb"
TEJ = "https://huggingface.co/datasets/tejhq/indian-markets/resolve/main/"
MEMBERSHIP = "https://raw.githubusercontent.com/aditya-jha/nse-historical-membership/86933d1e37e31f71fa0879cb1bb18b6bd4236f68/index_history/data/index_membership_history.csv"


def files() -> list[tuple[str, str]]:
    items = [("membership.csv", MEMBERSHIP)]
    items += [("symbol_history/nse.parquet", TEJ + "symbol_history/nse.parquet")]
    for year in range(2020, 2027):
        items += [(f"prices/{year}.parquet", TEJ + f"nse/year={year}/nse_{year}.parquet"),
                  (f"delivery/{year}.parquet", TEJ + f"delivery/nse/year={year}/nse_{year}.parquet"),
                  (f"actions/{year}.parquet", TEJ + f"actions/nse_{year}.parquet")]
    return items


def download(item: tuple[str, str], refresh: bool) -> dict:
    name, url = item
    path = RAW / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > 0 and not refresh:
        return {"file": name, "bytes": path.stat().st_size, "status": "cached"}
    part = path.with_suffix(path.suffix + ".part")
    start = part.stat().st_size if part.exists() else 0
    for attempt in range(3):
        headers = {"Range": f"bytes={start}-"} if start else {}
        try:
            with requests.get(url, headers=headers, stream=True, timeout=90) as response:
                response.raise_for_status()
                append = start > 0 and response.status_code == 206
                with part.open("ab" if append else "wb") as target:
                    for chunk in response.iter_content(1024 * 1024):
                        if chunk:
                            target.write(chunk)
            os.replace(part, path)
            return {"file": name, "bytes": path.stat().st_size, "status": "downloaded"}
        except requests.RequestException:
            start = part.stat().st_size if part.exists() else 0
            if attempt == 2:
                raise
    raise RuntimeError(name)


def sql_paths(kind: str) -> str:
    return "[" + ",".join("'" + (RAW / kind / f"{y}.parquet").as_posix().replace("'", "''") + "'" for y in range(2020, 2027)) + "]"


def build() -> dict:
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB))
    con.execute("CREATE OR REPLACE VIEW prices AS SELECT *, 'tej-bazaar' AS source FROM read_parquet(" + sql_paths("prices") + ") WHERE date >= DATE '2020-01-01'")
    con.execute("CREATE OR REPLACE VIEW delivery AS SELECT *, 'tej-bazaar' AS source FROM read_parquet(" + sql_paths("delivery") + ") WHERE date >= DATE '2020-01-01'")
    con.execute("CREATE OR REPLACE VIEW actions AS SELECT *, 'tej-bazaar' AS source FROM read_parquet(" + sql_paths("actions") + ")")
    membership_path = (RAW / "membership.csv").as_posix()
    history_path = (RAW / "symbol_history/nse.parquet").as_posix()
    con.execute(f"CREATE OR REPLACE VIEW membership AS SELECT *, 'aditya-jha/nse-historical-membership' AS source FROM read_csv_auto('{membership_path}', header=true) WHERE index_id = 221 AND (valid_to IS NULL OR valid_to >= DATE '2020-01-01')")
    con.execute(f"CREATE OR REPLACE VIEW symbol_history AS SELECT * FROM read_parquet('{history_path}')")
    con.execute("CREATE TABLE IF NOT EXISTS fyers_prices (date DATE, symbol VARCHAR, series VARCHAR, isin VARCHAR, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, volume BIGINT, source VARCHAR, source_hash VARCHAR, imported_at TIMESTAMPTZ, PRIMARY KEY(date,symbol,series))")
    con.execute("CREATE OR REPLACE VIEW latest_prices AS SELECT date,symbol,series,isin,open,high,low,close,volume,source FROM prices UNION ALL SELECT date,symbol,series,isin,open,high,low,close,volume,source FROM fyers_prices f WHERE f.date>(SELECT max(date) FROM prices)")
    ensure_supplement_views(con)
    schema = {table: [row[0] for row in con.execute(f"DESCRIBE {table}").fetchall()] for table in ("prices", "delivery", "actions", "membership", "symbol_history")}
    stats = {"schemas": schema, "generated_utc": datetime.now(timezone.utc).isoformat()}
    for table in ("prices", "delivery", "actions", "membership"):
        stats[table] = {"rows": con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]}
    stats["prices"].update(dict(zip(("min_date", "max_date", "sessions"), map(str, con.execute("SELECT min(date), max(date), count(DISTINCT date) FROM prices").fetchone()))))
    stats["prices"]["duplicate_keys"] = con.execute("SELECT count(*) FROM (SELECT date,symbol,series,count(*) n FROM prices GROUP BY 1,2,3 HAVING n>1)").fetchone()[0]
    stats["prices"]["invalid_ohlcv"] = con.execute("SELECT count(*) FROM prices WHERE open IS NULL OR high IS NULL OR low IS NULL OR close IS NULL OR volume IS NULL OR low<=0 OR high<low OR open<low OR open>high OR close<low OR close>high OR volume<0").fetchone()[0]
    stats["prices"]["null_isin"] = con.execute("SELECT count(*) FROM prices WHERE isin IS NULL OR trim(isin)='' ").fetchone()[0] if "isin" in schema["prices"] else None
    stats["delivery"]["duplicate_keys"] = con.execute("SELECT count(*) FROM (SELECT date,symbol,series,count(*) n FROM delivery GROUP BY 1,2,3 HAVING n>1)").fetchone()[0]
    stats["delivery"]["invalid_rows"] = con.execute("SELECT count(*) FROM delivery WHERE delivery_qty<0 OR volume<0 OR delivery_qty>volume OR delivery_pct<0 OR delivery_pct>100").fetchone()[0]
    stats["delivery"]["sessions_missing_against_prices"] = con.execute("SELECT count(*) FROM (SELECT DISTINCT date FROM prices EXCEPT SELECT DISTINCT date FROM delivery)").fetchone()[0]
    stats["membership"]["duplicate_intervals"] = con.execute("SELECT count(*) FROM (SELECT symbol,valid_from,count(*) n FROM membership GROUP BY 1,2 HAVING n>1)").fetchone()[0]
    stats["membership"]["open_count"] = con.execute("SELECT count(*) FROM membership WHERE valid_to IS NULL").fetchone()[0]
    stats["membership"]["sample_dates"] = {str(d): con.execute("SELECT count(DISTINCT symbol) FROM membership WHERE valid_from <= ? AND (valid_to IS NULL OR valid_to > ?)", [d,d]).fetchone()[0] for d in ("2020-01-01","2022-01-01","2024-01-01","2026-09-30")}
    stats["prices"]["member_days_missing"] = con.execute("SELECT count(*) FROM (SELECT DISTINCT p.date FROM prices p) d JOIN membership m ON m.valid_from<=d.date AND (m.valid_to IS NULL OR m.valid_to>d.date) LEFT JOIN prices p ON p.date=d.date AND p.symbol=m.symbol AND p.series='EQ' WHERE p.symbol IS NULL").fetchone()[0]
    stats["prices"]["member_days_missing_all_series"] = con.execute("SELECT count(*) FROM (SELECT DISTINCT p.date FROM prices p) d JOIN membership m ON m.valid_from<=d.date AND (m.valid_to IS NULL OR m.valid_to>d.date) LEFT JOIN prices p ON p.date=d.date AND p.symbol=m.symbol WHERE p.symbol IS NULL").fetchone()[0]
    stats["prices"]["largest_symbol_gaps"] = con.execute("SELECT m.symbol,count(*) n FROM (SELECT DISTINCT date FROM prices) d JOIN membership m ON m.valid_from<=d.date AND (m.valid_to IS NULL OR m.valid_to>d.date) LEFT JOIN prices p ON p.date=d.date AND p.symbol=m.symbol WHERE p.symbol IS NULL GROUP BY 1 ORDER BY n DESC LIMIT 10").fetchall()
    stats["prices"]["long_session_gaps"] = [(str(a), str(b), days) for a,b,days in con.execute("SELECT prev_date,date,date_diff('day',prev_date,date) AS gap_days FROM (SELECT date,lag(date) OVER (ORDER BY date) prev_date FROM (SELECT DISTINCT date FROM prices)) WHERE date_diff('day',prev_date,date)>4 ORDER BY date").fetchall()]
    stats["actions"]["split_bonus"] = con.execute("SELECT type,count(*) FROM actions WHERE lower(type) IN ('split','bonus') GROUP BY type").fetchall() if "type" in schema["actions"] else []
    stats["actions"]["split_bonus_missing_ratio"] = con.execute("SELECT count(*) FROM actions WHERE lower(type) IN ('split','bonus') AND (ratio_num IS NULL OR ratio_den IS NULL OR ratio_num<=0 OR ratio_den<=0) AND (type<>'split' OR face_value_from IS NULL OR face_value_to IS NULL)").fetchone()[0]
    stats["actions"]["split_bonus_missing_ratio_examples"] = con.execute("SELECT symbol,ex_date,type,raw_subject FROM actions WHERE lower(type) IN ('split','bonus') AND (ratio_num IS NULL OR ratio_den IS NULL OR ratio_num<=0 OR ratio_den<=0) AND (type<>'split' OR face_value_from IS NULL OR face_value_to IS NULL) LIMIT 7").fetchall()
    con.close()
    stats["storage_bytes"] = {"raw": sum(p.stat().st_size for p in RAW.rglob('*') if p.is_file()), "duckdb": DB.stat().st_size}
    stats["files"] = [{"file": name, "url": url, "bytes": (RAW/name).stat().st_size, "sha256": hashlib.sha256((RAW/name).read_bytes()).hexdigest()} for name,url in files()]
    (ROOT / "data" / "validation.json").write_text(json.dumps(stats, indent=2, default=str), encoding="utf-8")
    return stats


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="Re-download existing files")
    ap.add_argument("--refresh-current", action="store_true", help="Refresh only 2026 partitions")
    args = ap.parse_args()
    with ThreadPoolExecutor(max_workers=4) as pool:
        tasks = [pool.submit(download, item, args.refresh or (args.refresh_current and "2026.parquet" in item[0])) for item in files()]
        for task in as_completed(tasks):
            print(task.result(), flush=True)
    print(json.dumps(build(), indent=2, default=str))

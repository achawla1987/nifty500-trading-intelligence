"""Import normalized daily FYERS exports into the local DuckDB overlay.

CSV columns: date,symbol,open,high,low,close,volume. Optional isin,series.
The caller must supply completed, unadjusted NSE daily bars and preserve its
original provider response separately. No download credentials are stored here.
"""
import argparse
import hashlib
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import duckdb

DB = Path(__file__).resolve().parent / "data" / "nifty500.duckdb"


def import_csv(path: Path, source: str = 'FYERS', db_path: Path = DB) -> int:
    """Append completed bars from an explicitly named provider.

    The existing fyers_prices table is the legacy incremental overlay. A
    matching key is idempotent only when every price/identity field matches;
    revisions require separate reconciliation and cannot silently replace it.
    """
    if not source or not source.strip():
        raise ValueError('A nonempty source name is required')
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    con = duckdb.connect(str(db_path))
    con.execute("CREATE TABLE IF NOT EXISTS fyers_prices (date DATE, symbol VARCHAR, series VARCHAR, isin VARCHAR, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, volume BIGINT, source VARCHAR, source_hash VARCHAR, imported_at TIMESTAMPTZ, PRIMARY KEY(date,symbol,series))")
    escaped = path.as_posix().replace("'", "''")
    cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_csv_auto('{escaped}', header=true)").fetchall()]
    required = {"date","symbol","open","high","low","close","volume"}
    if not required.issubset(cols):
        raise ValueError("Missing required columns: " + ", ".join(sorted(required-set(cols))))
    series = "series" if "series" in cols else "'EQ'"
    isin = "isin" if "isin" in cols else "NULL"
    con.execute(f"CREATE TEMP TABLE incoming AS SELECT CAST(date AS DATE) date,upper(trim(symbol)) symbol,upper(trim(coalesce({series},'EQ'))) series,nullif(trim({isin}),'') isin,CAST(open AS DOUBLE) open,CAST(high AS DOUBLE) high,CAST(low AS DOUBLE) low,CAST(close AS DOUBLE) close,CAST(volume AS BIGINT) volume FROM read_csv_auto('{escaped}',header=true)")
    completed_before=datetime.now(ZoneInfo('Asia/Kolkata')).date()
    if con.execute("SELECT count(*) FROM incoming WHERE date<DATE '2020-01-01' OR date>=? OR symbol IS NULL OR symbol='' OR series IS NULL OR series='' OR open IS NULL OR high IS NULL OR low IS NULL OR close IS NULL OR volume IS NULL OR low<=0 OR high<low OR open<low OR open>high OR close<low OR close>high OR volume<0",[completed_before]).fetchone()[0]:
        raise ValueError("Invalid OHLCV or date in FYERS input")
    if con.execute("SELECT count(*) FROM (SELECT date,symbol,series,count(*) n FROM incoming GROUP BY 1,2,3 HAVING n>1)").fetchone()[0]:
        raise ValueError("Duplicate FYERS input keys")
    if con.execute('SELECT count(*) FROM incoming WHERE date<=(SELECT max(date) FROM prices)').fetchone()[0]:
        raise ValueError('Incremental bars overlap the published base history; reconcile separately')
    conflicts=con.execute("""SELECT count(*) FROM incoming i JOIN fyers_prices f USING(date,symbol,series)
        WHERE i.isin IS DISTINCT FROM f.isin OR i.open IS DISTINCT FROM f.open
          OR i.high IS DISTINCT FROM f.high OR i.low IS DISTINCT FROM f.low
          OR i.close IS DISTINCT FROM f.close OR i.volume IS DISTINCT FROM f.volume""").fetchone()[0]
    if conflicts:
        raise ValueError(f'{conflicts} existing incremental bars differ; reconcile source revision explicitly')
    new_count=con.execute("""SELECT count(*) FROM incoming i ANTI JOIN fyers_prices f
        ON i.date=f.date AND i.symbol=f.symbol AND i.series=f.series""").fetchone()[0]
    con.execute("BEGIN")
    try:
        con.execute("""INSERT INTO fyers_prices SELECT i.*, ?, ?, now() FROM incoming i
            ANTI JOIN fyers_prices f ON i.date=f.date AND i.symbol=f.symbol AND i.series=f.series""",
            [source.strip(),digest])
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    con.close()
    return new_count


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("csv", type=Path)
    parser.add_argument("--source", default="FYERS", help="Name of the provider that produced the CSV")
    args = parser.parse_args()
    print(f"Imported {import_csv(args.csv, args.source)} {args.source} bars")

"""Incremental per-symbol indicator Parquet builder."""
import csv
import hashlib
import json
from pathlib import Path
import duckdb
from indicators import calculate

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "data" / "indicators"
FIELDS = ["date","ema20","ema50","ema200","rsi14","atr14","adr5","adr10","adr20","nr4","nr7","bb_width","bb_squeeze","relative_volume","volume_expansion","delivery_pct","delivery_trend","unresolved_action","history_count"]


CHECKPOINT_INTERVAL = 50
QUARANTINE_FIELDS = ["symbol", "ex_date", "action_type", "reason"]
REVIEW_FIELDS = ["symbol", "date", "record_type", "reason", "detail"]


def _action_meta(action):
    if isinstance(action, dict):
        return action["ex_date"], action.get("type"), action.get("isin")
    return action[0], action[1], (action[6] if len(action) > 6 else None)


def _row_meta(row):
    if isinstance(row, dict):
        return row["date"], row.get("isin")
    return row[0], (row[7] if len(row) > 7 else None)


def quarantine_null_isin_actions(actions, symbol=None, quarantine_log=None):
    """Separate exact-ISIN actions from NULL-ISIN actions.

    ALL NULL-ISIN corporate actions are quarantined uniformly (never applied),
    regardless of whether the symbol has one or multiple known ISINs.
    """
    valid = []
    for action in actions:
        ex_date, kind, a_isin = _action_meta(action)
        if a_isin is None:
            if quarantine_log is not None:
                quarantine_log.append({
                    "symbol": symbol,
                    "ex_date": ex_date,
                    "action_type": kind,
                    "reason": "null_isin_corporate_action_quarantined",
                })
        else:
            valid.append(action)
    return valid


def partition_isin_segments(rows, symbol=None, review_flags=None):
    """Partition chronological EQ rows into contiguous exact-ISIN segments.

    Policy (shared by build_indicators.py, stock_ranking.py, and discovery_data.py):
    1. NULL-ISIN price bars are NEVER included in any segment or indicator
       calculation; each excluded bar is logged to review_flags.
    2. Missing-identity gaps are NEVER bridged (even for ISIN-A -> NULL -> ISIN-A).
       All indicator state resets after any NULL-ISIN gap or ISIN change so
       consecutive-session indicators (NR4, NR7, RSI, ATR, ADR, BB, volume,
       delivery) and moving averages (EMA20/50/200) remain strictly consistent
       and uncontaminated.
    3. When the same non-null ISIN resumes after one or more NULL-ISIN bars, a
       gap_reset entry is recorded in review_flags for auditability.

    Works on both 8-tuples (date, o, h, l, c, v, deliv, isin) and dicts.
    Returns a list of (isin, segment_rows) pairs with NULL-ISIN bars excluded.
    """
    segments = []
    current_isin = None
    current_rows = []
    pending_null_count = 0
    last_non_null_date = None

    for row in rows:
        day, isin = _row_meta(row)
        if isin is None:
            pending_null_count += 1
            if review_flags is not None:
                review_flags.append({
                    "symbol": symbol,
                    "date": day,
                    "record_type": "price_bar",
                    "reason": "excluded_null_isin_bar",
                    "detail": "NULL-ISIN bar excluded from indicator calculations",
                })
            continue

        if current_isin is None:
            current_isin = isin
            current_rows = [row]
            pending_null_count = 0
            last_non_null_date = day
            continue

        if isin == current_isin and pending_null_count == 0:
            current_rows.append(row)
            last_non_null_date = day
            continue

        if isin == current_isin and pending_null_count > 0 and review_flags is not None:
            review_flags.append({
                "symbol": symbol,
                "date": day,
                "record_type": "gap_reset",
                "reason": "null_isin_gap_full_reset",
                "detail": (f"Reset all indicator state for {isin} after "
                           f"{pending_null_count} NULL-ISIN bar(s) "
                           f"({last_non_null_date} -> {day})"),
            })

        segments.append((current_isin, current_rows))
        current_isin = isin
        current_rows = [row]
        pending_null_count = 0
        last_non_null_date = day

    if current_rows:
        segments.append((current_isin, current_rows))
    return segments


def write_audit_csv(path, fieldnames, rows):
    if not rows:
        return
    with Path(path).open("w", newline="", encoding="utf8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def merge_audit_csv(path, fieldnames, new_rows, replaced_symbols=None):
    """Deterministically merge audit rows into an existing CSV across incremental runs.

    - Rows for symbols NOT in replaced_symbols are preserved from the existing CSV.
    - Rows for symbols IN replaced_symbols are replaced by their entries in new_rows,
      so corrected source data clears stale audit entries.
    - Output is deduplicated and sorted by all field values, written atomically.
    """
    target = Path(path)
    replaced = set(replaced_symbols or ())
    seen = {}

    def _add(row):
        norm = {f: "" if row.get(f) is None else str(row.get(f)) for f in fieldnames}
        key = tuple(norm[f] for f in fieldnames)
        seen[key] = norm

    if target.is_file():
        with target.open("r", newline="", encoding="utf8") as handle:
            for existing in csv.DictReader(handle):
                if existing.get("symbol") in replaced:
                    continue
                _add(existing)

    for row in new_rows:
        _add(row)

    if not seen and not target.is_file():
        return

    tmp = target.with_suffix(target.suffix + ".tmp")
    with tmp.open("w", newline="", encoding="utf8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for key in sorted(seen):
            writer.writerow(seen[key])
    tmp.replace(target)


def calculate_by_isin(rows, actions=(), review_flags=None, quarantine_log=None, symbol=None):
    """Run indicators.calculate independently per contiguous exact-ISIN segment.

    NULL-ISIN price bars are excluded and force a full indicator reset if the
    same ISIN resumes afterward. ALL NULL-ISIN corporate actions are quarantined
    into quarantine_log and never applied.
    """
    valid_actions = quarantine_null_isin_actions(actions, symbol=symbol, quarantine_log=quarantine_log)
    segments = partition_isin_segments(rows, symbol=symbol, review_flags=review_flags)
    for seg_isin, seg_rows in segments:
        seg_start, seg_end = seg_rows[0][0], seg_rows[-1][0]
        seg_actions = [
            a[:6] for a in valid_actions
            if a[6] == seg_isin and seg_start <= a[0] <= seg_end
        ]
        bar_tuples = [r[:7] for r in seg_rows]
        yield from calculate(bar_tuples, seg_actions)



def _flush_checkpoint(out_dir, manifest_path, manifest, review_flags, quarantine_log, processed_symbols):
    """Persist audit CSVs atomically BEFORE updating manifest.json.

    If the process crashes after a checkpoint, already-manifested symbols have
    their audit rows safely persisted on disk. If it crashes between audit CSV
    writes and manifest.json, the next run reprocesses those symbols and
    merge_audit_csv deduplicates/replaces their rows cleanly.
    """
    if processed_symbols or review_flags or quarantine_log:
        merge_audit_csv(out_dir / "ambiguous_isin_review.csv", REVIEW_FIELDS, review_flags, replaced_symbols=processed_symbols)
        merge_audit_csv(out_dir / "quarantined_null_isin_actions.csv", QUARANTINE_FIELDS, quarantine_log, replaced_symbols=processed_symbols)
        review_flags.clear()
        quarantine_log.clear()
        processed_symbols.clear()
    tmp_manifest = manifest_path.with_suffix(".json.tmp")
    tmp_manifest.write_text(json.dumps(manifest, indent=2), encoding="utf8")
    tmp_manifest.replace(manifest_path)


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    db = duckdb.connect(str(ROOT / "data" / "nifty500.duckdb"))
    symbols = [r[0] for r in db.execute("SELECT DISTINCT symbol FROM membership ORDER BY symbol").fetchall()]
    manifest_path = OUT / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    changed = 0
    review_flags = []
    quarantine_log = []
    processed_symbols = set()
    for symbol in symbols:
        rows = db.execute("SELECT p.date,p.open,p.high,p.low,p.close,p.volume,d.delivery_pct,p.isin FROM latest_prices p LEFT JOIN latest_delivery d ON p.date=d.date AND p.symbol=d.symbol AND p.series=d.series WHERE p.symbol=? AND p.series='EQ' ORDER BY p.date", [symbol]).fetchall()
        if not rows:
            continue
        actions = db.execute("SELECT ex_date,type,ratio_num,ratio_den,face_value_from,face_value_to,isin FROM latest_actions WHERE symbol=? AND type IN ('split','bonus','demerger','merger','rights') ORDER BY ex_date", [symbol]).fetchall()
        digest = hashlib.sha256(repr((rows, actions)).encode()).hexdigest()
        target = OUT / (symbol.replace('/', '_').replace('\\', '_') + '.parquet')
        if manifest.get(symbol) == digest and target.exists():
            continue
        temp = target.with_suffix('.csv.tmp')
        with temp.open('w', newline='', encoding='utf8') as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(calculate_by_isin(rows, actions, review_flags=review_flags, quarantine_log=quarantine_log, symbol=symbol))
        escaped = temp.as_posix().replace("'", "''")
        dest = target.with_suffix('.parquet.tmp').as_posix().replace("'", "''")
        expressions = ["CAST(date AS DATE) date"]
        for field in FIELDS[1:]:
            typ = "BOOLEAN" if field in ("nr4","nr7","bb_squeeze","volume_expansion","unresolved_action") else "INTEGER" if field == "history_count" else "DOUBLE"
            expressions.append(f"TRY_CAST(NULLIF({field},'') AS {typ}) {field}")
        db.execute(f"COPY (SELECT {','.join(expressions)} FROM read_csv('{escaped}',header=true,all_varchar=true)) TO '{dest}' (FORMAT PARQUET, COMPRESSION ZSTD)")
        target.with_suffix('.parquet.tmp').replace(target)
        temp.unlink()
        manifest[symbol] = digest
        processed_symbols.add(symbol)
        changed += 1
        if changed % CHECKPOINT_INTERVAL == 0:
            print(f"Recalculated {changed} symbols", flush=True)
            _flush_checkpoint(OUT, manifest_path, manifest, review_flags, quarantine_log, processed_symbols)
    _flush_checkpoint(OUT, manifest_path, manifest, review_flags, quarantine_log, processed_symbols)
    path = (OUT / '*.parquet').as_posix().replace("'", "''")
    db.execute(f"CREATE OR REPLACE VIEW indicator_history AS SELECT regexp_extract(filename, '([^/\\\\]+)\\.parquet$', 1) AS symbol, * EXCLUDE(filename) FROM read_parquet('{path}',filename=true)")
    db.execute("CREATE OR REPLACE VIEW indicator_latest_eligible AS SELECT i.* FROM indicator_history i JOIN membership m ON i.symbol=m.symbol AND m.valid_from<=i.date AND (m.valid_to IS NULL OR i.date<m.valid_to) WHERE i.date=(SELECT max(date) FROM latest_prices)")
    print(f"Recalculated {changed}, total symbols {len(manifest)}")
    print("Historical rows", db.execute("SELECT count(*) FROM indicator_history").fetchone()[0])
    print("Latest eligible", db.execute("SELECT count(*) FROM indicator_latest_eligible").fetchone()[0])
    db.close()


if __name__ == '__main__':
    run()

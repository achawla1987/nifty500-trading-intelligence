"""Resumable completed-session refresh for local NIFTY 500 / All NSE discovery.

Uses the documented keyless TejHQ full-market snapshot for raw OHLCV, official
NSE full daily reports for delivery, and official NSE PR archives for actions.
FYERS completed CSVs remain an alternative; no broker credentials are used.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import time
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb
import requests

from build_indicators import run as build_indicators
from import_daily_supplements import import_csv as import_supplement
from import_fyers import import_csv as import_prices
from market_data import build as build_indices
from ranking_history import generate as generate_ranking, snapshot_dates
from sector_leaders import build as build_sector_research
from fibonacci_engine import build_pending as build_fibonacci_research

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "nifty500.duckdb"
OUT = ROOT / "data" / "refresh"
CACHE = OUT / "cache"
TEJ_STATUS = "https://api.tejhq.dev/v1/status"
TEJ_SNAPSHOT = "https://api.tejhq.dev/v1/snapshot/NSE?date={day}"
NSE_FULL = "https://archives.nseindia.com/products/content/sec_bhavdata_full_{stamp}.csv"
NSE_PR = "https://archives.nseindia.com/archives/equities/bhavcopy/pr/PR{stamp}.zip"


def _now_utc():
    return datetime.now(timezone.utc).isoformat()


def _yesterday_ist():
    return datetime.now(ZoneInfo("Asia/Kolkata")).date() - timedelta(days=1)


def _request(url: str, path: Path, validator=None, attempts: int = 3) -> bytes:
    if path.is_file() and path.stat().st_size:
        data = path.read_bytes()
        if validator is None or validator(data):
            return data
        raise ValueError(f"Cached source failed validation: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    last = None
    for attempt in range(attempts):
        try:
            response = requests.get(url, headers={"User-Agent": "Mozilla/5.0 (local NIFTY research)"},
                                    timeout=(8, 35))
            if response.status_code == 429:
                delay = min(int(response.headers.get("Retry-After", "10")), 90)
                time.sleep(max(delay, 10))
                continue
            response.raise_for_status()
            data = response.content
            if validator and not validator(data):
                raise ValueError(f"Unexpected source format: {url}")
            temp = path.with_suffix(path.suffix + ".part")
            temp.write_bytes(data)
            os.replace(temp, path)
            return data
        except (requests.RequestException, ValueError) as exc:
            last = exc
            if attempt < attempts - 1:
                time.sleep(2 ** attempt)
    raise RuntimeError(f"Source fetch failed {url}: {last}")


def provider_status() -> dict:
    response = requests.get(TEJ_STATUS, timeout=(8, 20))
    response.raise_for_status()
    data = response.json()
    date.fromisoformat(data["trading_date"])
    return data


def snapshot(day: date) -> list[dict]:
    raw = _request(TEJ_SNAPSHOT.format(day=day), CACHE / "tej" / f"{day}.json",
                   lambda content: content.lstrip().startswith(b"{"))
    payload = json.loads(raw)
    if payload.get("meta", {}).get("date") != str(day):
        raise ValueError(f"Tej snapshot date mismatch: {day}")
    rows = payload.get("data", [])
    if len(rows) < 1500 or payload["meta"].get("count") != len(rows):
        raise ValueError(f"Incomplete Tej full-market snapshot: {day}")
    seen = set()
    for row in rows:
        key = (row.get("symbol"), row.get("series"))
        if key in seen or not all(row.get(k) is not None for k in
                                  ("symbol", "series", "open", "high", "low", "close", "volume")):
            raise ValueError(f"Duplicate or incomplete Tej snapshot row: {day} {key}")
        seen.add(key)
        low, high = float(row["low"]), float(row["high"])
        if low <= 0 or not low <= float(row["open"]) <= high or not low <= float(row["close"]) <= high or int(row["volume"]) < 0:
            raise ValueError(f"Invalid Tej OHLCV: {day} {key}")
    return rows


def official_full(day: date) -> list[dict]:
    stamp = day.strftime("%d%m%Y")
    raw = _request(NSE_FULL.format(stamp=stamp), CACHE / "nse_full" / f"{day}.csv",
                   lambda content: content.lstrip().startswith(b"SYMBOL,"))
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
    if len(rows) < 1500:
        raise ValueError(f"Incomplete NSE full report {day}")
    clean = []
    seen = set()
    for item in rows:
        row = {k.strip(): (v or "").strip() for k, v in item.items() if k is not None}
        if datetime.strptime(row["DATE1"], "%d-%b-%Y").date() != day:
            raise ValueError(f"NSE full report date mismatch: {day}")
        key = (row["SYMBOL"], row["SERIES"])
        if key in seen:
            raise ValueError(f"Duplicate NSE full report key {day} {key}")
        seen.add(key)
        quantity, percent = row["DELIV_QTY"], row["DELIV_PER"]
        if quantity in ("", "-") and percent in ("", "-"):
            continue  # NSE explicitly has no delivery observation for this row.
        if quantity in ("", "-") or percent in ("", "-"):
            raise ValueError(f"Partial delivery fields in NSE report {day} {key}")
        clean.append({"date": str(day), "symbol": row["SYMBOL"], "series": row["SERIES"],
                      "volume": int(row["TTL_TRD_QNTY"]), "delivery_qty": int(quantity),
                      "delivery_pct": float(percent)})
    return clean


def pr_actions(day: date) -> list[dict]:
    stamp = day.strftime("%d%m%y")
    raw = _request(NSE_PR.format(stamp=stamp), CACHE / "nse_pr" / f"{day}.zip",
                   lambda content: content.startswith(b"PK\x03\x04"))
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        name = f"bc{day:%d%m%Y}.csv"
        if name not in archive.namelist():
            raise ValueError(f"Corporate-action member absent from NSE PR {day}")
        rows = list(csv.DictReader(io.StringIO(archive.read(name).decode("utf-8-sig"))))
    return [{**{k: (v or "").strip() for k, v in row.items()}, "_source_date": str(day)}
            for row in rows if row.get("SERIES", "").strip() == "EQ"]


def normalize_actions(pr_rows: list[dict], base_last: date, through: date) -> tuple[list[dict], list[str]]:
    actions = {}
    warnings = []
    for row in pr_rows:
        try:
            ex = date.fromisoformat(row["EX_DT"])
        except (ValueError, KeyError):
            if row.get("_source_date", "9999-12-31") > str(base_last):
                warnings.append(f"Missing ex-date in new PR notice for {row.get('SYMBOL')}")
            continue
        if not base_last < ex <= through:
            continue
        purpose = row["PURPOSE"].strip()
        upper = purpose.upper()
        if "FVSPLT" in upper or "SPLIT" in upper:
            kind = "split"
        elif "BONUS" in upper:
            kind = "bonus"
        elif "RGHT" in upper or "RIGHT" in upper:
            kind = "rights"
        elif "DEMERG" in upper:
            kind = "demerger"
        elif "MERGER" in upper or "AMALGAM" in upper:
            kind = "merger"
        elif "DIV" in upper:
            kind = "dividend"
        else:
            kind = "other"
        face_from = face_to = num = den = None
        if kind == "split":
            match = re.search(r"(?:FRM|FROM)\s+(?:RS|RE)\.?\s*(\d+(?:\.\d+)?)\s+TO\s+(?:RS|RE)\.?\s*(\d+(?:\.\d+)?)", upper)
            if match:
                face_from, face_to = map(float, match.groups())
            else:
                warnings.append(f"Unparsed split ratio {row['SYMBOL']} {ex}: {purpose}")
        if kind in ("bonus", "rights"):
            match = re.search(r"(\d+)\s*:\s*(\d+)", upper)
            if match:
                num, den = map(int, match.groups())
            elif kind == "bonus":
                warnings.append(f"Unparsed bonus ratio {row['SYMBOL']} {ex}: {purpose}")
        key = (row["SYMBOL"], ex, kind)
        record = {"exchange": "NSE", "symbol": row["SYMBOL"], "isin": "",
                  "company": row.get("SECURITY", ""), "ex_date": str(ex),
                  "record_date": row.get("RECORD_DT") or "", "type": kind,
                  "ratio_num": num, "ratio_den": den, "cash_amount": None,
                  "face_value_from": face_from, "face_value_to": face_to,
                  "raw_subject": purpose}
        if key in actions and actions[key]["raw_subject"] != purpose:
            warnings.append(f"Conflicting NSE action text {row['SYMBOL']} {ex}: {purpose}")
        else:
            actions[key] = record
    return list(actions.values()), list(dict.fromkeys(warnings))


def reconcile_verified_split_faces(actions: list[dict], db_path: Path = DB) -> list[dict]:
    """Repair only earlier null ratios when the same NSE notice now parses exactly.

    This is an explicit, logged source-parser correction. Existing non-null
    ratios, text, dates and source identity are never silently replaced.
    """
    corrected = []
    with duckdb.connect(str(db_path)) as con:
        for action in actions:
            if action["type"] != "split" or action["face_value_from"] is None:
                continue
            key = [action["symbol"], action["ex_date"], "split", action["raw_subject"]]
            old = con.execute("""SELECT face_value_from,face_value_to,source FROM export_actions
                WHERE symbol=? AND ex_date=? AND type=? AND raw_subject=?""", key).fetchone()
            if not old:
                continue
            expected = (action["face_value_from"], action["face_value_to"])
            if old[:2] == expected:
                continue
            if old[:2] != (None, None) or old[2] != "NSE PR corporate-action archive":
                raise ValueError(f"Existing split adjustment conflicts with verified NSE notice: {key}")
            con.execute("""UPDATE export_actions SET face_value_from=?,face_value_to=?
                WHERE symbol=? AND ex_date=? AND type=? AND raw_subject=?
                  AND face_value_from IS NULL AND face_value_to IS NULL
                  AND source='NSE PR corporate-action archive'""", [*expected, *key])
            corrected.append({"symbol": key[0], "ex_date": key[1], "raw_subject": key[3],
                              "old": [None, None], "new": list(expected)})
    return corrected


def warning_member_symbols(warnings: list[str], db_path: Path = DB) -> list[str]:
    symbols = set()
    for warning in warnings:
        for prefix in ("Unparsed split ratio ", "Unparsed bonus ratio ",
                       "Missing ex-date in new PR notice for ",
                       "Conflicting NSE action text "):
            if warning.startswith(prefix):
                symbols.add(warning[len(prefix):].split()[0])
                break
    symbols = sorted(symbols)
    if not symbols:
        return []
    with duckdb.connect(str(db_path), read_only=True) as con:
        return [r[0] for r in con.execute(
            "SELECT DISTINCT symbol FROM membership WHERE symbol IN (" +
            ",".join("?" for _ in symbols) + ")", symbols).fetchall()]


def _csv(path: Path, rows: list[dict], fields: list[str]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _log(record: dict):
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "execution_log.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, default=str) + "\n")
    (OUT / "last_run.json").write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")


def _coverage(issues: list[str], result: dict, db_path: Path = DB):
    with duckdb.connect(str(db_path), read_only=True) as con:
        for name, sql in (("ohlcv", "SELECT count(*),max(date) FROM latest_prices"),
                          ("delivery", "SELECT count(*),max(date) FROM latest_delivery"),
                          ("actions", "SELECT count(*),max(ex_date) FROM latest_actions"),
                          ("indicators", "SELECT count(*),max(date) FROM indicator_history"),
                          ("nifty50", "SELECT count(*),max(date) FROM market_indices WHERE index_name='Nifty 50'"),
                          ("nifty500", "SELECT count(*),max(date) FROM market_indices WHERE index_name='Nifty 500'")):
            count, last = con.execute(sql).fetchone()
            result[name] = {"rows": count, "latest": str(last) if last else None}
        result["membership_last_change"] = str(con.execute("SELECT max(valid_from) FROM membership").fetchone()[0])
        latest = result["ohlcv"]["latest"]
        base_last = con.execute("SELECT max(date) FROM prices").fetchone()[0]
        missing = con.execute("""WITH sessions AS (
                SELECT DISTINCT date FROM latest_prices WHERE date>?
            ), other_series AS (
                SELECT DISTINCT date,symbol FROM latest_prices WHERE date>? AND series<>'EQ'
            )
            SELECT d.date,m.symbol,CASE WHEN b.symbol IS NULL THEN 'no price row'
                ELSE 'only non-EQ series' END reason
            FROM sessions d JOIN membership m ON m.valid_from<=d.date
              AND (m.valid_to IS NULL OR m.valid_to>d.date)
            LEFT JOIN latest_prices eq ON eq.date=d.date AND eq.symbol=m.symbol AND eq.series='EQ'
            LEFT JOIN other_series b ON b.date=d.date AND b.symbol=m.symbol
            WHERE eq.symbol IS NULL ORDER BY d.date,m.symbol""", [base_last, base_last]).fetchall()
        _csv(OUT / "missing_symbols.csv", [{"date": str(d), "symbol": s, "reason": reason}
                                           for d, s, reason in missing],
             ["date", "symbol", "reason"])
        result["missing_eq_members_latest"] = sum(str(d) == latest for d, _, _ in missing)
        result["missing_member_sessions"] = len(missing)
        member_counts = con.execute("""SELECT count(DISTINCT m.symbol),
                count(DISTINCT CASE WHEN p.symbol IS NOT NULL THEN m.symbol END),
                count(DISTINCT CASE WHEN d.symbol IS NOT NULL THEN m.symbol END),
                count(DISTINCT CASE WHEN i.symbol IS NOT NULL THEN m.symbol END)
            FROM membership m
            LEFT JOIN latest_prices p ON p.symbol=m.symbol AND p.date=? AND p.series='EQ'
            LEFT JOIN latest_delivery d ON d.symbol=p.symbol AND d.date=p.date AND d.series=p.series
            LEFT JOIN indicator_history i ON i.symbol=p.symbol AND i.date=p.date
            WHERE m.valid_from<=? AND (m.valid_to IS NULL OR m.valid_to>?)""",
            [latest, latest, latest]).fetchone()
        result["latest_membership_coverage"] = dict(zip(
            ("stored_members", "eq_price", "delivery", "indicators"), member_counts))
        changes = con.execute("""WITH recent AS (
                SELECT symbol,date,isin,lag(isin) OVER(PARTITION BY symbol ORDER BY date) previous_isin
                FROM latest_prices WHERE series='EQ' AND date>=?
            ) SELECT date,symbol,previous_isin,isin FROM recent
            WHERE date>? AND previous_isin IS NOT NULL AND isin IS NOT NULL
              AND previous_isin<>isin ORDER BY date,symbol""",
            [base_last - timedelta(days=30), base_last]).fetchall()
        _csv(OUT / "isin_changes.csv", [{"date": str(d), "symbol": s, "previous_isin": old,
                                        "current_isin": new} for d,s,old,new in changes],
             ["date", "symbol", "previous_isin", "current_isin"])
        result["isin_changes_after_base"] = len(changes)
    result["issues"] = issues
    result["latest_ranking"] = max(snapshot_dates(), default=None)
    (OUT / "coverage.json").write_text(json.dumps(result, indent=2), encoding="utf-8")


def refresh(through: str | None = None, fyers_csv: Path | None = None,
            skip_ranking: bool = False, universe: list[str] | None = None) -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    lock = OUT / "refresh.lock"
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise RuntimeError(f"Refresh already running or stale lock exists: {lock}") from exc
    with os.fdopen(descriptor, "w") as handle:
        handle.write(f"pid={os.getpid()} started={_now_utc()}\n")
    result = {"started_utc": _now_utc(), "mode": "FYERS CSV" if fyers_csv else "TejHQ keyless snapshot",
              "requested_through": through, "new_price_rows": 0, "new_delivery_rows": 0,
              "new_action_rows": 0, "rankings_created": 0, "universes": universe or ["n500"]}
    issues = []
    warnings = []
    try:
        status = None if fyers_csv else provider_status()
        latest_source = date.fromisoformat(status["trading_date"]) if status else _yesterday_ist()
        cutoff = min(date.fromisoformat(through) if through else latest_source,
                     latest_source, _yesterday_ist())
        result["through"] = str(cutoff)
        result["provider_status"] = status
        with duckdb.connect(str(DB), read_only=True) as con:
            base_last = con.execute("SELECT max(date) FROM prices").fetchone()[0]
            action_base_last = con.execute("SELECT max(ex_date) FROM actions").fetchone()[0]
            index_last = con.execute("SELECT max(date) FROM market_indices WHERE index_name='Nifty 50'").fetchone()[0]
        if cutoff > index_last:
            build_indices(workers=4, through=str(cutoff))
        with duckdb.connect(str(DB), read_only=True) as con:
            sessions = [r[0] for r in con.execute("""SELECT date FROM market_indices
                WHERE index_name='Nifty 50' AND date>? AND date<=?
                INTERSECT SELECT date FROM market_indices WHERE index_name='Nifty 500'
                ORDER BY date""", [base_last, cutoff]).fetchall()]
            existing = {r[0] for r in con.execute("SELECT DISTINCT date FROM fyers_prices WHERE date>?", [base_last]).fetchall()}
        if fyers_csv:
            result["new_price_rows"] += import_prices(Path(fyers_csv), "FYERS completed CSV")
        else:
            for day in sessions:
                if day in existing:
                    continue
                try:
                    bars = snapshot(day)
                    path = OUT / "normalized" / "prices" / f"{day}.csv"
                    _csv(path, [{"date": str(day), **r} for r in bars],
                         ["date", "symbol", "series", "isin", "open", "high", "low", "close", "volume"])
                    result["new_price_rows"] += import_prices(path, "TejHQ NSE bhavcopy snapshot")
                    print(f"Price session {day}: {len(bars)} bars", flush=True)
                except Exception as exc:
                    issues.append(f"price {day}: {exc}")
            # Delivery is independent: retry every missing NSE report even when
            # its corresponding price session was imported on an earlier run.
            with duckdb.connect(str(DB), read_only=True) as con:
                delivered = {r[0] for r in con.execute("SELECT DISTINCT date FROM export_delivery WHERE date>?", [base_last]).fetchall()}
            for day in sessions:
                if day in delivered:
                    continue
                try:
                    official = official_full(day)
                    with duckdb.connect(str(DB), read_only=True) as con:
                        volumes = {(s, se): v for s, se, v in con.execute(
                            "SELECT symbol,series,volume FROM latest_prices WHERE date=?", [day]).fetchall()}
                    valid = [r for r in official if volumes.get((r["symbol"], r["series"])) == r["volume"]]
                    if not valid:
                        raise ValueError("No delivery rows matched imported OHLCV volume")
                    if len(valid) < len(official):
                        result.setdefault("unmatched_official_delivery_rows", {})[str(day)] = len(official) - len(valid)
                    path = OUT / "normalized" / "delivery" / f"{day}.csv"
                    _csv(path, valid, ["date", "symbol", "series", "volume", "delivery_qty", "delivery_pct"])
                    result["new_delivery_rows"] += import_supplement(path, "delivery", "NSE full daily report")
                    print(f"Delivery session {day}: {len(valid)} rows", flush=True)
                except Exception as exc:
                    issues.append(f"delivery {day}: {exc}")
            # PR files are read from two weeks before the source cutoff to
            # capture advance notices whose ex date falls in the new period.
            with duckdb.connect(str(DB), read_only=True) as con:
                pr_days = [r[0] for r in con.execute("""SELECT date FROM market_indices
                    WHERE index_name='Nifty 50' AND date>=? AND date<=? ORDER BY date""",
                    [base_last - timedelta(days=14), cutoff]).fetchall()]
            notices = []
            failed_pr = []
            for day in pr_days:
                try:
                    notices.extend(pr_actions(day))
                except Exception as exc:
                    failed_pr.append(str(day))
                    issues.append(f"corporate actions {day}: {exc}")
            actions, warnings = normalize_actions(notices, action_base_last, cutoff)
            result["warnings"] = warnings
            result["warning_member_symbols"] = warning_member_symbols(warnings)
            if result["warning_member_symbols"]:
                issues.append("Unresolved corporate-action notices affect stored membership symbols")
            result["pr_sessions_checked"] = len(pr_days) - len(failed_pr)
            result["pr_sessions_missing"] = failed_pr
            if actions:
                corrected = reconcile_verified_split_faces(actions)
                result["split_face_reconciliations"] = corrected
                path = OUT / "normalized" / "actions" / f"through_{cutoff}.csv"
                _csv(path, actions, ["exchange", "symbol", "isin", "company", "ex_date",
                                      "record_date", "type", "ratio_num", "ratio_den", "cash_amount",
                                      "face_value_from", "face_value_to", "raw_subject"])
                result["new_action_rows"] = import_supplement(path, "actions", "NSE PR corporate-action archive")
        with duckdb.connect(str(DB), read_only=True) as con:
            have_prices = {r[0] for r in con.execute("SELECT DISTINCT date FROM latest_prices WHERE date>? AND date<=?", [base_last, cutoff]).fetchall()}
        missing_sessions = [str(d) for d in sessions if d not in have_prices]
        result["missing_price_sessions"] = missing_sessions
        if missing_sessions:
            issues.append("Ranking stopped: missing completed stock-price sessions")
        elif not fyers_csv and result.get("pr_sessions_missing"):
            issues.append("Ranking stopped: incomplete official corporate-action archive coverage")
        else:
            with duckdb.connect(str(DB), read_only=True) as con:
                indicator_last = con.execute("SELECT max(date) FROM indicator_history").fetchone()[0]
                price_last = con.execute("SELECT max(date) FROM latest_prices").fetchone()[0]
            if (result["new_price_rows"] or result["new_delivery_rows"] or
                    result["new_action_rows"] or result.get("split_face_reconciliations") or
                    indicator_last != price_last):
                build_indicators()
                result["indicator_refresh"] = "recomputed_changed_symbols"
            else:
                result["indicator_refresh"] = "skipped_unchanged"
            if not skip_ranking:
                for day in sessions:
                    if day not in have_prices:
                        continue
                    for uni in (universe or ["n500"]):
                        outcome = generate_ranking(str(day), universe=uni)
                        if outcome["status"] == "created":
                            result["rankings_created"] += 1
                        print(f"Ranking {day} [{uni}]: {outcome['status']}", flush=True)
                try:
                    result["sector_research"] = build_sector_research()
                except Exception as exc:
                    warnings.append(f"Sector research unavailable: {type(exc).__name__}: {exc}")
                    result["warnings"] = warnings
                try:
                    result["fibonacci_research"] = build_fibonacci_research()
                except Exception as exc:
                    warnings.append(f"Fibonacci research unavailable: {type(exc).__name__}: {exc}")
                    result["warnings"] = warnings
        clean = not missing_sessions and not result.get("pr_sessions_missing") and not issues
        result["status"] = (("data_only" if skip_ranking else
                             "complete_with_warnings" if warnings else "complete")
                            if clean else "partial")
    except Exception as exc:
        issues.append(f"fatal: {type(exc).__name__}: {exc}")
        result["status"] = "failed"
    finally:
        result["finished_utc"] = _now_utc()
        _coverage(issues, result)
        if result["status"] in ("complete", "complete_with_warnings"):
            (OUT / "last_success.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
        _log(result)
        lock.unlink(missing_ok=True)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--through", help="Completed date cutoff YYYY-MM-DD")
    parser.add_argument("--fyers-csv", type=Path, help="Use an already completed FYERS export instead of Tej snapshots")
    parser.add_argument("--skip-ranking", action="store_true", help="Import and validate data only")
    parser.add_argument("--universe", action="append", default=None,
                        choices=["n500", "nse_all_eq"],
                        help="Ranking universe(s); repeat for both (default: n500)")
    args = parser.parse_args()
    summary = refresh(args.through, args.fyers_csv, args.skip_ranking, args.universe)
    print(json.dumps(summary, indent=2, default=str))
    raise SystemExit(0 if summary["status"] in ("complete", "complete_with_warnings", "data_only") else 1)

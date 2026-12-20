"""Immutable daily discovery snapshots and point-in-time rank movements."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

import duckdb

from build_indicators import QUARANTINE_FIELDS, write_audit_csv
from stock_ranking import ROOT, rank_stocks, write_outputs

HISTORY = ROOT / "data" / "ranking_history"
LEGACY = ROOT / "data" / "rankings_phase62"
CONFIG = ROOT / "ranking_config.json"


def snapshot_dates(root: Path = ROOT, universe: str = "n500") -> list[str]:
    dates = set()
    for base in (root / "data" / "ranking_history", root / "data" / "rankings_phase62"):
        if not base.exists():
            continue
        for day_folder in base.glob("????-??-??"):
            # Check universe subfolder first
            candidate = day_folder / universe / "all_stocks.parquet"
            if candidate.is_file():
                dates.add(day_folder.name)
            # Legacy fallback only for n500: flat path at date root
            elif universe == "n500" and (day_folder / "all_stocks.parquet").is_file():
                dates.add(day_folder.name)
    return sorted(dates)


def snapshot_file(day: str, root: Path = ROOT, universe: str = "n500") -> Path:
    """Resolve the ranking snapshot for the requested universe.

    Resolution order:
    1. data/ranking_history/YYYY-MM-DD/<universe>/all_stocks.parquet
    2. (n500 only) data/ranking_history/YYYY-MM-DD/all_stocks.parquet
    3. data/rankings_phase62/YYYY-MM-DD/all_stocks.parquet

    anse never falls back to the legacy flat path.
    """
    history = root / "data" / "ranking_history" / day
    universe_path = history / universe / "all_stocks.parquet"
    if universe_path.is_file():
        return universe_path
    # Legacy fallback only for n500
    if universe == "n500":
        legacy = history / "all_stocks.parquet"
        if legacy.is_file():
            return legacy
    phase62 = root / "data" / "rankings_phase62" / day / "all_stocks.parquet"
    if phase62.is_file():
        return phase62
    raise FileNotFoundError(f"No saved ranking for {day} (universe={universe})")


def _rows(day: str, root: Path = ROOT, universe: str = "n500") -> dict[str, dict]:
    path = snapshot_file(day, root, universe)
    with duckdb.connect(":memory:") as con:
        cur = con.execute("SELECT symbol,overall_rank,overall_score FROM read_parquet(?)", [str(path)])
        return {symbol: {"rank": rank, "score": score} for symbol, rank, score in cur.fetchall()}


def comparison_dates(day: str, prior_dates: list[str]) -> tuple[str | None, str | None]:
    previous = max((d for d in prior_dates if d < day), default=None)
    current = date.fromisoformat(day)
    monday = current - timedelta(days=current.weekday())
    prior_monday = monday - timedelta(days=7)
    weekly = max((d for d in prior_dates if prior_monday <= date.fromisoformat(d) < monday), default=None)
    return previous, weekly


def movement_rows(current: dict, previous: dict, day: str, prior_day: str | None,
                  kind: str, week_rank: dict | None = None) -> list[dict]:
    """Positive rank_change means improvement; absent ranks remain null.

    When prior_day is None (no comparison snapshot exists), no stock is classified
    as a Top 20 entrant, newly ranked, exit, or emerging; no_comparison is True.
    When prior_day is present, genuine Top 20 entrants (old > 20 -> rank <= 20) are
    distinguished from newly ranked stocks (old is None -> rank is not None).
    """
    has_comparison = prior_day is not None
    previous = previous or {}
    output = []
    for symbol in sorted(set(current) | set(previous)):
        now = current.get(symbol, {})
        then = previous.get(symbol, {})
        rank = now.get("rank")
        old = then.get("rank") if has_comparison else None
        if not has_comparison:
            change = None
            entry = False
            newly_ranked = False
            exit_ = False
            stable = False
            emerging = False
            no_comparison = True
        else:
            no_comparison = False
            change = old - rank if rank is not None and old is not None else None
            newly_ranked = rank is not None and old is None
            entry = rank is not None and rank <= 20 and old is not None and old > 20
            exit_ = old is not None and old <= 20 and (rank is None or rank > 20)
            stable = bool(rank is not None and rank <= 20 and old is not None and old <= 20 and
                          (week_rank is None or (week_rank.get(symbol, {}).get("rank") is not None and
                                                  week_rank[symbol]["rank"] <= 20)))
            emerging = bool(rank is not None and rank <= 50 and old is not None and old > 100)
        output.append({"date": day, "comparison": kind, "comparison_date": prior_day,
                       "symbol": symbol, "current_rank": rank, "previous_rank": old,
                       "rank_change": change, "current_score": now.get("score"),
                       "previous_score": then.get("score") if has_comparison else None,
                       "top20_entrant": entry, "top20_exit": exit_,
                       "improving": change is not None and change > 0,
                       "losing_rank": change is not None and change < 0,
                       "consistently_strong": stable, "newly_emerging": emerging,
                       "newly_ranked": newly_ranked, "no_comparison": no_comparison})
    return output


def _write_movement(folder: Path, name: str, rows: list[dict]):
    fields = ("date", "comparison", "comparison_date", "symbol", "current_rank", "previous_rank",
              "rank_change", "current_score", "previous_score", "top20_entrant", "top20_exit",
              "improving", "losing_rank", "consistently_strong", "newly_emerging",
              "newly_ranked", "no_comparison")
    path = folder / (name + ".csv")
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    with duckdb.connect(":memory:") as con:
        con.execute("COPY (SELECT * FROM read_csv_auto(?,header=true)) TO ? (FORMAT PARQUET,COMPRESSION ZSTD)",
                    [str(path), str(folder / (name + ".parquet"))])


def generate(day: str, db_path: Path = ROOT / "data" / "nifty500.duckdb",
             root: Path = ROOT, verify_existing: bool = False,
             universe: str = "n500") -> dict:
    date.fromisoformat(day)
    universe_query = "all_eq" if universe == "nse_all_eq" else "membership"
    final = root / "data" / "ranking_history" / day / universe
    if final.exists() and not verify_existing:
        return {"date": day, "universe": universe, "status": "existing_immutable", "path": str(final)}
    history_base = root / "data" / "ranking_history"
    history_base.mkdir(parents=True, exist_ok=True)
    cfg = json.loads((root / "ranking_config.json").read_text(encoding="utf-8"))
    quarantine_log = []
    with duckdb.connect(str(db_path), read_only=True) as con:
        rows = rank_stocks(day, con, cfg, quarantine_log=quarantine_log, universe_query=universe_query)
    if not rows:
        raise ValueError(f"No ranked universe for {day} ({universe})")
    with tempfile.TemporaryDirectory(prefix="ranking-build-", dir=history_base) as scratch:
        folder = Path(scratch)
        write_outputs(rows, folder, cfg)
        write_audit_csv(folder / "quarantined_null_isin_actions.csv", QUARANTINE_FIELDS, quarantine_log)
        previous_day, previous_week = comparison_dates(day, snapshot_dates(root, universe))
        current = {r["symbol"]: {"rank": r.get("overall_rank"), "score": r.get("overall_score")}
                   for r in rows}
        daily = movement_rows(current, _rows(previous_day, root, universe) if previous_day else {}, day,
                              previous_day, "previous_session")
        weekly_prior = _rows(previous_week, root, universe) if previous_week else {}
        weekly = movement_rows(current, weekly_prior, day, previous_week, "previous_week",
                               weekly_prior if previous_week else None)
        _write_movement(folder, "daily_movement", daily)
        _write_movement(folder, "weekly_movement", weekly)
        summary = json.loads((folder / "summary.json").read_text())
        summary.update({"previous_session": previous_day, "previous_week": previous_week,
                        "daily_top20_entrants": sum(r["top20_entrant"] for r in daily),
                        "weekly_top20_entrants": sum(r["top20_entrant"] for r in weekly),
                        "universe": universe})
        (folder / "summary.json").write_text(json.dumps(summary, indent=2))
        if final.exists():
            actual = hashlib.sha256((folder / "all_stocks.csv").read_bytes()).hexdigest()
            expected = hashlib.sha256((final / "all_stocks.csv").read_bytes()).hexdigest()
            if actual != expected:
                raise ValueError(f"Immutable ranking {day} ({universe}) differs from recalculation; review source revision")
            return {"date": day, "universe": universe, "status": "verified_existing", "sha256": actual}
        for attempt in range(8):
            try:
                folder.replace(final)
                break
            except PermissionError:
                if attempt == 7:
                    raise
                time.sleep(0.5 * (attempt + 1))
        return {"date": day, "universe": universe, "status": "created", "path": str(final), **summary}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("date")
    parser.add_argument("--verify-existing", action="store_true")
    parser.add_argument("--universe", default="n500", choices=["n500", "anse", "nse_all_eq"])
    args = parser.parse_args()
    print(json.dumps(generate(args.date, verify_existing=args.verify_existing,
                              universe=args.universe), indent=2, default=str))

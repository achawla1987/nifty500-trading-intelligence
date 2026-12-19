"""Saved-ranking-only sector breadth, leaders and emerging-strength descriptions."""
from __future__ import annotations

import csv
import hashlib
import json
from collections import defaultdict
from datetime import date
from pathlib import Path

import duckdb

from discovery_data import available_snapshots, load_rankings, movement_data
from sector_rotation import ROOT, load_config, read_history

OUT = ROOT / "data/sector_rotation"


def verified(row: dict, day: str) -> bool:
    """A dated mapping and a ranked member are required for stock analysis."""
    return mapped(row, day) and row.get("overall_rank") is not None and row.get("overall_score") is not None


def mapped(row: dict, day: str) -> bool:
    status = row.get("sector_mapping_status") or ""
    valid = (status == "legacy_direct_index_proxy" or
             (day >= "2023-07-01" and status == "official_2023_taxonomy_with_reviewed_index_proxy"))
    return (str(row.get("date")) == day and valid and bool(row.get("sector_index"))
            and (not row.get("industry_available_date") or str(row["industry_available_date"]) <= day))


def _breadth(rows: list[dict], field: str, positive) -> tuple[int, int, float | None]:
    values = [r.get(field) for r in rows if r.get(field) is not None]
    numerator = sum(bool(positive(value)) for value in values)
    return numerator, len(values), 100 * numerator / len(values) if values else None


def sector_breadth(rows: list[dict], day: str) -> list[dict]:
    grouped = defaultdict(list)
    mapped_counts = defaultdict(int)
    for row in rows:
        if mapped(row, day):
            mapped_counts[row["sector_index"]] += 1
        if verified(row, day):
            grouped[row["sector_index"]].append(row)
    output = []
    for sector, group in sorted(grouped.items()):
        item = {"date": day, "sector": sector,
                "mapped_constituent_stocks": mapped_counts[sector],
                "ranked_stocks": len(group)}
        for label, field, check in (
            ("positive_momentum", "momentum_21d_pct", lambda x: x > 0),
            ("positive_rs", "rs_nifty50_3m", lambda x: x > 0),
        ):
            yes, denominator, pct = _breadth(group, field, check)
            item.update({label + "_count": yes, label + "_denominator": denominator,
                         label + "_pct": pct})
        output.append(item)
    return output


def attach_ema_breadth(breadth: list[dict], price_rows: list[dict]) -> list[dict]:
    """price_rows: dated symbol, sector, close, ema20, ema50 from existing store."""
    by_sector = defaultdict(list)
    for row in price_rows:
        by_sector[row["sector"]].append(row)
    for item in breadth:
        group = by_sector.get(item["sector"], [])
        for n in (20, 50):
            valid = [r for r in group if r.get("close") is not None and r.get(f"ema{n}") is not None]
            yes = sum(r["close"] > r[f"ema{n}"] for r in valid)
            denominator = len(valid)
            pct = 100 * yes / denominator if denominator else None
            item.update({f"above_ema{n}_count": yes,
                         f"above_ema{n}_denominator": denominator,
                         f"above_ema{n}_pct": pct})
    return breadth


def ema_rows(day: str, rows: list[dict], db_path: Path = ROOT / "data/nifty500.duckdb") -> list[dict]:
    eligible = {r["symbol"]: r["sector_index"] for r in rows if verified(r, day)}
    if not eligible:
        return []
    with duckdb.connect(str(db_path), read_only=True) as con:
        data = con.execute("""SELECT p.symbol,p.close,i.ema20,i.ema50
            FROM latest_prices p JOIN indicator_history i ON p.symbol=i.symbol AND p.date=i.date
            WHERE p.date=? AND p.series='EQ'""", [day]).fetchall()
    return [{"symbol": symbol, "sector": eligible[symbol], "close": close,
             "ema20": ema20, "ema50": ema50}
            for symbol, close, ema20, ema50 in data if symbol in eligible]


def leaders(rows: list[dict], day: str, count: int = 5,
            daily_moves: list[dict] | None = None,
            weekly_moves: list[dict] | None = None) -> list[dict]:
    moves = {kind: {r["symbol"]: r.get("rank_change") for r in records}
             for kind, records in (("daily", daily_moves or []), ("weekly", weekly_moves or []))}
    grouped = defaultdict(list)
    for row in rows:
        if verified(row, day):
            grouped[row["sector_index"]].append(row)
    result = []
    for sector, group in sorted(grouped.items()):
        group.sort(key=lambda r: (-r["overall_score"], r["symbol"]))
        for rank, row in enumerate(group[:count], 1):
            result.append({"date": day, "sector": sector, "sector_rank": rank,
                           "symbol": row["symbol"], "company_name": row.get("company_name"),
                           "overall_score": row["overall_score"], "market_rank": row["overall_rank"],
                           "rs_nifty50_3m": row.get("rs_nifty50_3m"),
                           "rs_sector_3m": row.get("rs_sector_3m"),
                           "daily_trend": row.get("daily_trend"), "weekly_trend": row.get("weekly_trend"),
                           "momentum_21d_pct": row.get("momentum_21d_pct"),
                           "momentum_acceleration_pct": row.get("momentum_acceleration_pct"),
                           "accumulation_score": row.get("factor_accumulation"),
                           "daily_rank_change": moves["daily"].get(row["symbol"]),
                           "weekly_rank_change": moves["weekly"].get(row["symbol"])})
    return result


def highlights(rows: list[dict], day: str) -> list[dict]:
    grouped = defaultdict(list)
    for row in rows:
        if verified(row, day):
            grouped[row["sector_index"]].append(row)
    result = []
    for sector, group in sorted(grouped.items()):
        metrics = (
            ("Strongest relative strength", "rs_nifty50_3m"),
            ("Fastest momentum improvement", "momentum_acceleration_pct"),
            ("Strongest accumulation", "factor_accumulation"),
        )
        for label, field in metrics:
            eligible = [r for r in group if r.get(field) is not None]
            if eligible:
                winner = min(eligible, key=lambda r: (-r[field], r["symbol"]))
                result.append({"date": day, "sector": sector, "classification": label,
                               "symbol": winner["symbol"], "value": winner[field]})
        aligned = [r for r in group if r.get("daily_trend") == "up" and r.get("weekly_trend") == "up"]
        if aligned:
            winner = min(aligned, key=lambda r: (-r["overall_score"], r["symbol"]))
            result.append({"date": day, "sector": sector, "classification": "Best daily and weekly alignment",
                           "symbol": winner["symbol"], "value": winner["overall_score"]})
    return result


def emerging(rows: list[dict], prior_rows: list[dict], day: str, prior_day: str,
             cfg: dict) -> list[dict]:
    if not prior_day or (date.fromisoformat(day) - date.fromisoformat(prior_day)).days > 10:
        return []
    prior = {r["symbol"]: r for r in prior_rows if verified(r, prior_day)}
    grouped = defaultdict(list)
    for row in rows:
        if verified(row, day):
            grouped[row["sector_index"]].append(row)
    output = []
    for sector, group in sorted(grouped.items()):
        peers = sorted(r["rs_sector_3m"] for r in group if r.get("rs_sector_3m") is not None)
        if not peers:
            continue
        cutoff = peers[min(len(peers)-1, int(len(peers) * cfg["emerging_peer_percentile"]))]
        for row in group:
            old = prior.get(row["symbol"])
            if not old or old.get("sector_index") != sector:
                continue
            now_rs, old_rs = row.get("rs_nifty50_3m"), old.get("rs_nifty50_3m")
            sector_rs = row.get("rs_sector_3m")
            acceleration = row.get("momentum_acceleration_pct")
            if (now_rs is None or old_rs is None or sector_rs is None or acceleration is None):
                continue
            if (now_rs > old_rs and acceleration > 0
                    and row.get("daily_trend") == "up" and row.get("weekly_trend") == "up"
                    and (old.get("daily_trend") != "up" or old.get("weekly_trend") != "up")
                    and sector_rs > cfg["emerging_min_sector_relative_pct"] and sector_rs >= cutoff):
                output.append({"date": day, "prior_date": prior_day, "sector": sector,
                               "symbol": row["symbol"], "company_name": row.get("company_name"),
                               "overall_rank": row["overall_rank"], "overall_score": row["overall_score"],
                               "rs_nifty50_3m_change": now_rs-old_rs,
                               "momentum_acceleration_pct": acceleration,
                               "rs_sector_3m": sector_rs,
                               "evidence": "RS improved; momentum accelerating; at least one trend turned up; daily/weekly now up; top-quartile sector-relative strength"})
    return sorted(output, key=lambda r: (r["overall_rank"], r["symbol"]))


def _write_csv_parquet(rows: list[dict], path: Path) -> bool:
    if not rows or path.with_suffix(".parquet").exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp.csv")
    columns = list(dict.fromkeys(k for row in rows for k in row))
    with temporary.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader(); writer.writerows(rows)
    parquet = path.with_suffix(".parquet")
    with duckdb.connect(":memory:") as con:
        con.execute("COPY (SELECT * FROM read_csv_auto(?, header=true, all_varchar=false)) TO ? (FORMAT PARQUET, COMPRESSION ZSTD)", [str(temporary), str(parquet)])
    temporary.replace(path)
    return True


def build(root: Path = ROOT, cfg: dict | None = None) -> dict:
    """Publish immutable dated outputs; reruns skip existing snapshot files."""
    cfg = cfg or load_config()
    history = read_history(root / "data/nifty500.duckdb", cfg)
    out = root / "data/sector_rotation"
    history_dir = out / "history"
    history_dir.mkdir(parents=True, exist_ok=True)
    existing = sorted(history_dir.glob("through_*.parquet"))
    last = existing[-1].stem.removeprefix("through_") if existing else ""
    manifest = history_dir / "manifest.json"
    prior_manifest = json.loads(manifest.read_text(encoding="utf-8")) if manifest.is_file() else None
    def fingerprint(through):
        content = json.dumps([r for r in history if r["date"] <= through],
                             sort_keys=True, default=str, separators=(",", ":"))
        return hashlib.sha256(content.encode("utf-8")).hexdigest()
    if prior_manifest and (prior_manifest.get("through") != last or
                           prior_manifest.get("fingerprint") != fingerprint(last) or
                           prior_manifest.get("config") != cfg):
        raise RuntimeError("Historical sector source/config changed; preserve existing snapshots and use a reviewed versioned rebuild")
    new_rows = [r for r in history if r["date"] > last]
    if new_rows:
        _write_csv_parquet(new_rows, history_dir / f"through_{new_rows[-1]['date']}.csv")
        last = new_rows[-1]["date"]
    if last:
        manifest.write_text(json.dumps({"through": last, "fingerprint": fingerprint(last),
                                        "config": cfg}, indent=2), encoding="utf-8")
    history_by_day = defaultdict(list)
    for row in history:
        history_by_day[row["date"]].append(row)
    dates = list(reversed(available_snapshots(root)))
    created = 0
    for i, day in enumerate(dates):
        folder = out / "snapshots" / day
        if (folder / "completed.json").is_file():
            marker = json.loads((folder / "completed.json").read_text(encoding="utf-8"))
            if marker.get("config") != cfg:
                raise RuntimeError(f"Sector snapshot config changed for {day}; use a reviewed versioned rebuild")
            continue
        rotation = history_by_day.get(day, [])
        if not rotation:
            continue
        rows = load_rankings(day, root)
        daily = movement_data(day, "daily", root)
        weekly = movement_data(day, "weekly", root)
        breadth = attach_ema_breadth(sector_breadth(rows, day), ema_rows(day, rows, root / "data/nifty500.duckdb"))
        by_sector = {r["sector"]: r for r in breadth}
        for r in rotation:
            r.update(by_sector.get(r["sector"], {}))
            r["date"] = day
        created += _write_csv_parquet(rotation, folder / "sector_rotation.csv")
        created += _write_csv_parquet(leaders(rows, day, cfg["leader_count"], daily, weekly), folder / "sector_leaders.csv")
        created += _write_csv_parquet(highlights(rows, day), folder / "sector_highlights.csv")
        prior_day = dates[i-1] if i else None
        candidates = emerging(rows, load_rankings(prior_day, root) if prior_day else [], day, prior_day, cfg)
        created += _write_csv_parquet(candidates, folder / "emerging_leaders.csv")
        (folder / "completed.json").write_text(json.dumps({"date": day,
            "status": "complete", "emerging_count": len(candidates),
            "config": cfg}, indent=2), encoding="utf-8")
    return {"history_rows": len(history), "new_history_rows": len(new_rows),
            "saved_dates": len(dates), "new_files": created}


if __name__ == "__main__":
    print(json.dumps(build(), indent=2))

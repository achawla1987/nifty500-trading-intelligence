"""Pure display shaping for the local discovery dashboard.

All values come from saved ranking rows or existing refresh reports.
"""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo


def readable_date(value) -> str:
    if value is None:
        return "Unavailable"
    try:
        return date.fromisoformat(str(value)[:10]).strftime("%d %b %Y")
    except ValueError:
        return "Unavailable"


def refresh_time_ist(value) -> str:
    if not value:
        return "Unavailable"
    try:
        instant = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if instant.tzinfo is None:
            return "Unavailable"
        return instant.astimezone(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y, %H:%M IST")
    except ValueError:
        return "Unavailable"


def pipeline_label(status: str | None, running: bool = False) -> str:
    if running:
        return "Running"
    return {
        "complete": "Complete",
        "complete_with_warnings": "Complete with Warnings",
        "failed": "Failed",
        "partial": "Partial",
        "data_only": "Data only",
    }.get(status, "Not run" if not status else "Unknown")


def rank_change_text(change) -> str:
    if change is None:
        return "—"
    value = int(change)
    if value > 0:
        return f"↑ {value}"
    if value < 0:
        return f"↓ {abs(value)}"
    return "— 0"


def short_categories(value: str | None) -> str:
    parts = [p.strip() for p in (value or "").split(" | ") if p.strip()]
    if not parts:
        return "—"
    return parts[0] if len(parts) == 1 else f"{parts[0]} +{len(parts)-1}"


def category_list(value: str | None) -> list[str]:
    """Return all assigned categories in order for untruncated display."""
    return [p.strip() for p in (value or "").split(" | ") if p.strip()]


def display_sector(value: str | None) -> str:
    """Shorten only long display labels; saved and exported sectors stay intact."""
    return {
        "Automobile and Auto Components": "Auto & Components",
        "Fast Moving Consumer Goods": "FMCG",
        "Media, Entertainment & Publication": "Media & Entertainment",
        "Oil, Gas & Consumable Fuels": "Oil, Gas & Fuels",
    }.get(value, value or "Unclassified")


def ranking_display_rows(rows: list[dict]) -> list[dict]:
    """Compact visible columns; CSV export retains its existing full columns."""
    return [
        {
            "Rank": r.get("overall_rank"),
            "Symbol": r["symbol"],
            "Company": r.get("company_name") or "Name unavailable",
            "Score": round(r["overall_score"], 2) if r.get("overall_score") is not None else None,
            "Sector": display_sector(r.get("sector")),
            "Category": short_categories(r.get("categories")),
            "Day Δ": rank_change_text(r.get("daily_rank_change")),
            "Week Δ": rank_change_text(r.get("weekly_rank_change")),
        }
        for r in rows
    ]


def movement_groups(records: list[dict]) -> dict:
    comparison_date = records[0].get("comparison_date") if records else None
    comparison_available = bool(comparison_date) and not (records and records[0].get("no_comparison"))
    if not comparison_available:
        return {
            "comparison_date": None,
            "comparison_available": False,
            "entrants": [],
            "newly_ranked": [],
            "exits": [],
            "strong": [],
            "improvers": [],
            "decliners": [],
        }
    current = [r for r in records if r.get("current_rank") is not None]
    known = [r for r in current if r.get("rank_change") is not None]
    return {
        "comparison_date": comparison_date,
        "comparison_available": True,
        "entrants": sorted((r for r in records if r.get("top20_entrant") and r.get("previous_rank") is not None),
                           key=lambda r: (r.get("current_rank") is None, r.get("current_rank") or 9999)),
        "newly_ranked": sorted((r for r in current if r.get("newly_ranked") or r.get("previous_rank") is None),
                               key=lambda r: r["current_rank"]),
        "exits": sorted((r for r in records if r.get("top20_exit")),
                        key=lambda r: (r.get("previous_rank") is None, r.get("previous_rank") or 9999)),
        "strong": sorted((r for r in current if r.get("consistently_strong")),
                         key=lambda r: r["current_rank"]),
        "improvers": sorted((r for r in known if r["rank_change"] > 0),
                            key=lambda r: (-r["rank_change"], r["symbol"])),
        "decliners": sorted((r for r in known if r["rank_change"] < 0),
                            key=lambda r: (r["rank_change"], r["symbol"])),
    }


def movement_display_rows(records: list[dict], limit: int = 7) -> list[dict]:
    return [
        {"Symbol": r["symbol"], "Previous": r.get("previous_rank"),
         "Current": r.get("current_rank"), "Change": rank_change_text(r.get("rank_change"))}
        for r in records[:limit]
    ]


def quality_summary(rows: list[dict], refresh: dict, selected_day: str) -> dict:
    """Keep latest coverage separate from the selected snapshot's quality flags."""
    coverage = refresh.get("coverage") or {}
    member_coverage = coverage.get("latest_membership_coverage") or {}
    coverage_day = (coverage.get("ohlcv") or {}).get("latest")
    matching_coverage = coverage_day == selected_day
    price_count = member_coverage.get("eq_price")
    delivery_count = member_coverage.get("delivery")
    stored_count = member_coverage.get("stored_members")
    missing_prices = (stored_count - price_count if matching_coverage and
                      isinstance(stored_count, int) and isinstance(price_count, int) else None)
    missing_delivery = (price_count - delivery_count if matching_coverage and
                        isinstance(price_count, int) and isinstance(delivery_count, int) else None)
    unresolved = sum(bool(r.get("last_unresolved_action")) or
                     "unresolved action" in (r.get("quality_flags") or "").lower() for r in rows)
    run = refresh.get("last_run") or {}
    warnings = list(dict.fromkeys([*(run.get("warnings") or []), *(run.get("issues") or [])]))
    return {
        "coverage_day": coverage_day,
        "missing_prices": missing_prices,
        "missing_delivery": missing_delivery,
        "unresolved_actions": unresolved,
        "isin_changes": coverage.get("isin_changes_after_base") if matching_coverage else None,
        "missing_symbols": ([r for r in refresh.get("missing_symbols", [])
                             if r.get("date") == selected_day] if matching_coverage else []),
        "isin_review": refresh.get("isin_changes", []) if matching_coverage else [],
        "unranked": [r for r in rows if r.get("overall_rank") is None],
        "warnings": warnings,
    }


def coverage_caption(coverage: dict, universe_mode: str) -> str:
    """Format universe coverage dict into a one-line caption."""
    mode_label = "NIFTY 500" if universe_mode == "n500" else "All NSE EQ"
    eligible = coverage.get("eligible_symbols", 0)
    ranked = coverage.get("ranked_symbols", 0)
    unranked = coverage.get("unranked_count", 0)
    isin_avail = coverage.get("isin_available", 0)
    isin_unavail = coverage.get("isin_unavailable", 0)
    mem_verified = coverage.get("membership_verified", 0)
    mem_unverified = coverage.get("membership_unverified", 0)
    parts = [f"{mode_label}: {ranked} ranked / {eligible} eligible"]
    if isin_unavail:
        parts.append(f"ISIN unavailable: {isin_unavail}")
    if mem_unverified:
        parts.append(f"Membership unverified: {mem_unverified}")
    if unranked:
        reason_summary = "; ".join(f"{k}: {v}" for k, v in sorted(coverage.get("unranked_reasons", {}).items()))
        parts.append(f"Unranked: {unranked} ({reason_summary})")
    return " · ".join(parts)


def unranked_reason_rows(rows: list[dict]) -> list[dict]:
    """Group unranked rows by reason for display."""
    from collections import defaultdict
    groups = defaultdict(list)
    for r in rows:
        if r.get("overall_rank") is not None and r.get("overall_score") is not None:
            continue
        reason = r.get("unranked_reason") or r.get("quality_flags") or "Unavailable"
        reason_key = str(reason).split(";")[0].split("|")[0].strip() or "Unavailable"
        groups[reason_key].append(r)
    return [{"Reason": k, "Count": len(v), "Symbols": ", ".join(r["symbol"] for r in v[:10])}
            for k, v in sorted(groups.items(), key=lambda x: -len(x[1]))]


def sector_display_rows(rows: list[dict]) -> list[dict]:
    def pct(value):
        return None if value is None else round(value, 2)
    return [{"Rank": r.get("sector_rank"), "Sector index": r["sector"],
             "Quadrant": r["quadrant"], "Previous": r.get("daily_previous_quadrant"),
             "1m %": pct(r.get("one_month_pct")), "3m %": pct(r.get("three_month_pct")),
             "6m %": pct(r.get("six_month_pct")),
             "RS vs N50 %": pct(r.get("rs_nifty50_3m_pct")),
             "RS acceleration": pct(r.get("relative_acceleration_pct")),
             "Day Δ": rank_change_text(r.get("daily_rank_change")),
             "Week Δ": rank_change_text(r.get("weekly_rank_change"))}
            for r in rows]


def breadth_display_rows(rows: list[dict]) -> list[dict]:
    def fmt(r, field):
        n = r.get(field + "_count")
        d = r.get(field + "_denominator")
        p = r.get(field + "_pct")
        return f"{n}/{d} · {p:.1f}%" if d and p is not None else "Unavailable"
    return [{"Mapped": r.get("mapped_constituent_stocks"),
             "Ranked": r.get("ranked_stocks"),
             "> EMA20": fmt(r, "above_ema20"),
             "> EMA50": fmt(r, "above_ema50"),
             "Momentum +": fmt(r, "positive_momentum"),
             "RS +": fmt(r, "positive_rs")} for r in rows]


def breadth_metric_items(row: dict) -> list[dict]:
    """Shape breadth counts and ratios for inline KPI display."""
    def ratio_item(label: str, field: str) -> dict:
        n = row.get(field + "_count")
        d = row.get(field + "_denominator")
        p = row.get(field + "_pct")
        if d and p is not None:
            return {"label": label, "value": f"{p:.1f}%", "subtext": f"{n}/{d} stocks"}
        return {"label": label, "value": "Unavailable", "subtext": "No valid data"}

    mapped = row.get("mapped_constituent_stocks")
    ranked = row.get("ranked_stocks")
    return [
        {"label": "Mapped", "value": str(mapped) if mapped is not None else "Unavailable", "subtext": "proxy stocks"},
        {"label": "Ranked", "value": str(ranked) if ranked is not None else "Unavailable", "subtext": "eligible dated"},
        ratio_item("> EMA20", "above_ema20"),
        ratio_item("> EMA50", "above_ema50"),
        ratio_item("Momentum +", "positive_momentum"),
        ratio_item("RS +", "positive_rs"),
    ]


def quadrant_counts(rotation_rows: list[dict]) -> dict[str, int]:
    """Count sectors in each descriptive rotation quadrant."""
    counts = {"Leading": 0, "Improving": 0, "Weakening": 0, "Lagging": 0, "Unavailable": 0}
    for row in rotation_rows:
        label = row.get("quadrant") or "Unavailable"
        counts[label if label in counts else "Unavailable"] += 1
    return counts


def plottable_sector_rows(rotation_rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Separate sectors with valid non-null quadrant coordinates from unavailable rows."""
    plottable, unavailable = [], []
    for row in rotation_rows:
        if (row.get("quadrant") != "Unavailable"
                and row.get("rs_nifty50_3m_pct") is not None
                and row.get("relative_acceleration_pct") is not None):
            plottable.append(row)
        else:
            unavailable.append(row)
    return plottable, unavailable


def parse_explanation(text: str | None) -> dict:
    """Split a semicolon-delimited ranking explanation into prose and key=value metrics.

    Any token without a clean key=value split is preserved verbatim as a summary bullet.
    """
    summary_points: list[str] = []
    metrics: list[dict] = []
    for raw in (text or "").split(";"):
        token = raw.strip()
        if not token:
            continue
        if "=" in token:
            key, val = token.split("=", 1)
            key, val = key.strip(), val.strip()
            if key and val:
                metrics.append({"Component": key, "Value": val})
                continue
        summary_points.append(token)
    return {"summary_points": summary_points, "metrics": metrics}


def fibonacci_structure_summary(result: dict | None) -> list[dict]:
    """Return status/direction metadata for all six Fibonacci structures."""
    timeframes = (result or {}).get("timeframes") or {}
    labels = {"short": "20", "medium": "60", "long": "120"}
    unit = {"daily": "d", "weekly": "w"}
    items: list[dict] = []
    for timeframe in ("daily", "weekly"):
        tf_data = timeframes.get(timeframe) or {}
        for horizon in ("short", "medium", "long"):
            entry = tf_data.get(horizon) or {}
            status = entry.get("status") or "unavailable"
            available = status == "available"
            direction = (entry.get("direction") or "unavailable").title() if available else status.replace("_", " ").title()
            items.append({
                "timeframe": timeframe,
                "horizon": horizon,
                "label": f"{timeframe.title()} {labels[horizon]}{unit[timeframe]}",
                "status": status,
                "direction": direction,
                "available": available,
            })
    return items


def format_nearest_level(level: dict | None) -> dict:
    """Format one nearest potential support/resistance reference across all six structures."""
    if not level or level.get("price") is None:
        return {"available": False, "price_text": "Unavailable", "detail_text": "No reference level", "distance_text": "—"}
    ratio = level.get("ratio")
    ratio_text = f"{ratio * 100:.1f}%" if ratio is not None else ""
    distance = level.get("distance_pct")
    distance_text = f"{distance:+.2f}%" if distance is not None else "—"
    parts = [p for p in (level.get("timeframe"), level.get("horizon"), level.get("kind"), ratio_text) if p]
    return {
        "available": True,
        "price_text": f"₹{level['price']:,.2f}",
        "detail_text": " · ".join(parts),
        "distance_text": f"Distance vs close: {distance_text}",
    }


def fibonacci_level_rows(frame: dict, horizon: str) -> list[dict]:
    item = frame.get(horizon) or {}
    return [{"Type": level["kind"].title(), "Ratio": f"{level['ratio']*100:.1f}%",
             "Price ₹": round(level["price"], 2),
             "Price vs level %": round(level["distance_pct"], 2)}
            for level in item.get("levels", [])]


def fibonacci_anchor_text(item: dict) -> str:
    if item.get("status") != "available":
        return "No confirmed swing for this horizon"
    low, high = item["low"], item["high"]
    return (f"{item['direction'].title()} · low ₹{low['price']:.2f} on {readable_date(low['pivot_date'])} "
            f"(confirmed {readable_date(low['confirmation_date'])}, available {readable_date(low['available_date'])}) · "
            f"high ₹{high['price']:.2f} on {readable_date(high['pivot_date'])} "
            f"(confirmed {readable_date(high['confirmation_date'])}, available {readable_date(high['available_date'])})")

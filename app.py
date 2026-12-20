"""Local NIFTY 500 / All NSE stock discovery dashboard with an explicit EOD refresh action."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import streamlit as st

from discovery_charts import (daily_figure, factor_score_figure, relative_strength_figure,
                              sector_history_figure, sector_quadrant_figure, weekly_figure)
from discovery_data import (FACTOR_NAMES, attach_movements, available_snapshots, csv_bytes,
                            filter_rankings, freshness, load_fibonacci_snapshot, load_rankings,
                            load_sector_history, load_sector_snapshot, movement_data, ranked_only,
                            refresh_metadata, snapshot_path, stock_detail)
from discovery_ui import (breadth_metric_items, category_list, fibonacci_anchor_text,
                          fibonacci_level_rows, fibonacci_structure_summary, format_nearest_level,
                          movement_display_rows, movement_groups, parse_explanation,
                          pipeline_label, plottable_sector_rows, quadrant_counts, quality_summary,
                          rank_change_text, ranking_display_rows, readable_date, refresh_time_ist,
                          sector_display_rows)


@st.cache_data(ttl=120, max_entries=6, show_spinner=False)
def _rankings(day: str, universe: str, snapshot_mtime: int):
    return load_rankings(day, universe=universe)


@st.cache_data(ttl=120, max_entries=6, show_spinner=False)
def _freshness(day: str, db_mtime: int):
    return freshness(day)


@st.cache_data(ttl=120, max_entries=24, show_spinner="Reading stock history…")
def _detail(symbol: str, day: str, ranking: dict, db_mtime: int):
    return stock_detail(symbol, day, ranking)


@st.cache_data(ttl=120, max_entries=30, show_spinner=False)
def _movements(day: str, kind: str, universe: str, file_mtime: int):
    return movement_data(day, kind, universe=universe)


@st.cache_data(ttl=120, max_entries=8, show_spinner=False)
def _sectors(day: str, file_mtime: int):
    return load_sector_snapshot(day)


@st.cache_data(ttl=120, max_entries=24, show_spinner=False)
def _sector_history(sector: str, day: str, file_mtime: int):
    return load_sector_history(sector, day)


@st.cache_data(ttl=120, max_entries=48, show_spinner=False)
def _fibonacci(symbol: str, day: str, file_mtime: int):
    return load_fibonacci_snapshot(symbol, day)


def _open_stock(symbol: str):
    st.session_state.selected_symbol = symbol
    st.session_state.nav_page = "Stock Details"
    st.rerun()


def _detail_changed():
    st.session_state.selected_symbol = st.session_state.detail_stock_selector


def _load_sector_data(day: str) -> tuple[dict[str, list[dict]] | None, Path]:
    folder = Path(__file__).resolve().parent / "data" / "sector_rotation"
    snapshot = folder / "snapshots" / day / "sector_rotation.parquet"
    if not snapshot.is_file():
        return None, folder
    return _sectors(day, snapshot.stat().st_mtime_ns), folder


def _freshness_panel(day: str, dates: dict, latest_saved_day: str, refresh: dict):
    last_success = refresh.get("last_success")
    last_run = refresh.get("last_run")
    status = pipeline_label((last_run or {}).get("status"), refresh.get("running", False))
    nifty50, nifty500 = dates["nifty_50"], dates["nifty_500"]
    benchmark = readable_date(nifty50) if nifty50 == nifty500 else "Dates differ"

    left, right = st.columns([5, 1])
    with left:
        st.caption(
            f"Saved ranking: **{readable_date(day)}** · Completed-session research · Not live · "
            f"Last successful refresh: **{refresh_time_ist((last_success or {}).get('finished_utc'))}** · "
            f"Pipeline: **{status}**"
        )
    with right:
        with st.popover("Data freshness", width="stretch"):
            items = [
                ("Stock OHLCV", readable_date(dates["stock_ohlcv"])),
                ("Indicators", readable_date(dates["indicators"])),
                ("Delivery", readable_date(dates["delivery"])),
                ("Benchmarks", benchmark),
            ]
            c1, c2 = st.columns(2)
            for idx, (label, value) in enumerate(items):
                target = c1 if idx % 2 == 0 else c2
                target.metric(label, value)
            if nifty50 != nifty500:
                st.caption(f"Benchmark dates: NIFTY 50 {readable_date(nifty50)} · "
                           f"NIFTY 500 {readable_date(nifty500)}")

    if not dates["ranking_is_latest_stock_date"] and day == latest_saved_day:
        st.error("The saved ranking does not match the latest stock/indicator date. "
                 "Regenerate the ranking before treating it as current research.")
    elif day != latest_saved_day:
        st.info("Historical snapshot selected. Freshness dates describe the latest local data; "
                "charts below stop at the selected date.")
    if status == "Failed":
        st.error("The latest refresh failed. Saved research remains historical; "
                 "inspect Data quality for logged issues.")


def _selected_table_row(key: str):
    state = st.session_state.get(key) or {}
    selected = state.get("selection", {}).get("rows", [])
    symbols = st.session_state.get(key + "_symbols", [])
    if selected and selected[0] < len(symbols):
        st.session_state.selected_symbol = symbols[selected[0]]
        st.session_state.nav_page = "Stock Details"


def _selected_sector_row(key: str):
    state = st.session_state.get(key) or {}
    selected = state.get("selection", {}).get("rows", [])
    sectors = st.session_state.get(key + "_sectors", [])
    if selected and selected[0] < len(sectors):
        st.session_state.sector_inspect = sectors[selected[0]]


def _table(rows: list[dict], key: str, height: int = 420, show_caption: bool = True):
    st.session_state[key + "_symbols"] = [r["symbol"] for r in rows]
    st.dataframe(
        ranking_display_rows(rows), hide_index=True, width="stretch", height=height,
        key=key, on_select=lambda: _selected_table_row(key), selection_mode="single-row",
        row_height=32,
        column_config={
            "Rank": st.column_config.NumberColumn(width=55, format="%d"),
            "Symbol": st.column_config.TextColumn(width=100),
            "Company": st.column_config.TextColumn(width=210),
            "Score": st.column_config.NumberColumn(width=72, format="%.2f"),
            "Sector": st.column_config.TextColumn(width=165,
                help="Short display label where needed; full sector appears in Stock Details and CSV."),
            "Category": st.column_config.TextColumn(width=125,
                help="First category shown; full categories appear in stock details and CSV export."),
            "Day Δ": st.column_config.TextColumn(width=68, help="↑ means rank improved"),
            "Week Δ": st.column_config.TextColumn(width=68, help="↑ means rank improved"),
        },
    )
    if show_caption:
        st.caption("Select a row to open Stock Details. ↑ means places gained; ↓ means places lost.")


def _pick_stock(rows: list[dict], key: str, label: str = "Open stock details"):
    if not rows:
        return
    labels = {r["symbol"]: f"{r['symbol']} · {r.get('company_name') or 'Name unavailable'}" for r in rows}
    symbols = [r["symbol"] for r in rows]
    left, right = st.columns([4, 1])
    symbol = left.selectbox("Stock", symbols, format_func=lambda x: labels[x], key=key)
    if right.button(label, key=key + "_open", width="stretch"):
        _open_stock(symbol)


def _quality_panel(rows: list[dict], day: str, refresh: dict):
    quality = quality_summary(rows, refresh, day)
    number = lambda value: "Unavailable" if value is None else str(value)
    st.markdown("**Data quality**")
    st.caption(
        f"Missing EQ prices: **{number(quality['missing_prices'])}** · "
        f"Missing delivery with price: **{number(quality['missing_delivery'])}** · "
        f"Unresolved action history: **{quality['unresolved_actions']}** · "
        f"ISIN changes for review: **{number(quality['isin_changes'])}** · "
        f"Unranked: **{len(quality['unranked'])}** · "
        f"Pipeline warnings/issues: **{len(quality['warnings'])}**"
    )
    with st.expander("Review gaps and warnings"):
        st.caption("Action-history counts include stocks whose earlier price segment was excluded "
                   "after an unresolved adjustment; they do not imply a missing current bar.")
        if quality["coverage_day"] != day:
            st.info(f"Price, delivery and ISIN coverage is available for "
                    f"{readable_date(quality['coverage_day'])}, not this saved ranking date.")
        if quality["missing_symbols"]:
            st.markdown("**Missing EQ member prices**")
            st.dataframe(quality["missing_symbols"], hide_index=True, width="stretch", height=190)
        if quality["isin_review"]:
            st.markdown("**Observed ISIN changes to verify**")
            st.dataframe(quality["isin_review"], hide_index=True, width="stretch", height=190)
        if quality["unranked"]:
            st.markdown("**Unranked eligible stocks**")
            st.dataframe([{"Symbol": r["symbol"], "Reason": r.get("unranked_reason") or
                           r.get("quality_flags") or "Unavailable"} for r in quality["unranked"]],
                         hide_index=True, width="stretch", height=230)
        if quality["warnings"]:
            st.markdown("**Latest pipeline warnings and issues**")
            for warning in quality["warnings"]:
                st.write(f"• {warning}")
        if not quality["warnings"] and not quality["unranked"] and not quality["missing_symbols"]:
            st.caption("No gaps in the available reports for this selection.")


def _movement_panel(daily: list[dict], weekly: list[dict]):
    st.markdown("**Ranking movement**")
    for tab, label, records in zip(st.tabs(["Daily", "Weekly"]),
                                   ("Daily", "Weekly"), (daily, weekly)):
        with tab:
            if not records:
                st.caption(f"No saved {label.lower()} comparison for this date.")
                continue
            groups = movement_groups(records)
            if not groups.get("comparison_available"):
                st.caption(f"No prior {label.lower()} comparison snapshot available for this date.")
                continue
            st.caption(f"Compared with {readable_date(groups['comparison_date'])}. "
                       "Positive change means an improved rank.")
            sections = [
                ("New Top 20 entrants", "entrants"),
                ("Left the Top 20", "exits"),
                ("Consistently strong", "strong"),
            ]
            if groups.get("newly_ranked"):
                sections.insert(1, ("Newly ranked", "newly_ranked"))
            for title, key_name in sections:
                items = groups[key_name]
                chips = " · ".join(f"`{r['symbol']}`" for r in items) if items else "None"
                st.markdown(f"**{title} ({len(items)}):** {chips}")
            left, right = st.columns(2)
            with left:
                st.markdown("**Biggest improvers**")
                st.dataframe(movement_display_rows(groups["improvers"], limit=6),
                             hide_index=True, width="stretch", height=235, row_height=30)
            with right:
                st.markdown("**Biggest decliners**")
                st.dataframe(movement_display_rows(groups["decliners"], limit=6),
                             hide_index=True, width="stretch", height=235, row_height=30)


def _sector_snapshot_card(sector_data: dict[str, list[dict]] | None):
    if not sector_data:
        return
    rotation = sorted(sector_data.get("sector_rotation") or [],
                      key=lambda r: (r.get("sector_rank") is None, r.get("sector_rank") or 999, r["sector"]))
    if not rotation:
        return
    with st.container(border=True):
        st.markdown("**Sector snapshot**")
        counts = quadrant_counts(rotation)
        st.caption(f"Leading **{counts['Leading']}** · Improving **{counts['Improving']}** · "
                   f"Weakening **{counts['Weakening']}** · Lagging **{counts['Lagging']}** · "
                   "Switch to the **Sector Rotation** tab for the quadrant plot and drill-down.")
        top_sectors = rotation[:5]
        st.dataframe(
            [{"#": r.get("sector_rank"), "Sector": r["sector"], "Quadrant": r.get("quadrant"),
              "3m RS %": round(r["rs_nifty50_3m_pct"], 2) if r.get("rs_nifty50_3m_pct") is not None else None}
             for r in top_sectors],
            hide_index=True, width="stretch", height=195, row_height=30,
        )


def _sector_analysis(day: str, ranking_rows: list[dict], sector_data: dict[str, list[dict]] | None = None):
    loaded, folder = _load_sector_data(day)
    data = sector_data if sector_data is not None else loaded
    if not data:
        st.info("No saved sector research for this ranking date. "
                "Run sector_leaders.py to build dated research outputs.")
        return

    rotation = sorted(data["sector_rotation"], key=lambda r: (r.get("sector_rank") is None,
                       r.get("sector_rank") or 999, r["sector"]))
    counts = quadrant_counts(rotation)

    # Quadrant summary strip
    q_cols = st.columns(4)
    for col, label in zip(q_cols, ("Leading", "Improving", "Weakening", "Lagging")):
        with col:
            with st.container(border=True):
                st.metric(label, counts[label])
    st.caption(
        f"Completed-session sector price indices · {readable_date(day)}. "
        "Quadrants use 3-month relative return and its 1-month acceleration versus NIFTY 50 "
        "around zero-percent boundaries. Descriptive labels only, not licensed RRG values."
    )

    sectors = [r["sector"] for r in rotation]
    if not sectors:
        st.info("No sector rows available for this date.")
        return
    if st.session_state.get("sector_inspect") not in sectors:
        st.session_state.sector_inspect = sectors[0]
    selected = st.session_state.sector_inspect

    # Load history for optional trail & drill-down chart
    history_dir = folder / "history"
    latest_chunk = max(history_dir.glob("through_*.parquet"), default=None)
    history = _sector_history(selected, day, latest_chunk.stat().st_mtime_ns) if latest_chunk else []

    # Main split view: 4-quadrant chart + selectable ranking table
    left, right = st.columns([1.2, 1.0])
    with left:
        trail_col, _ = st.columns([1, 2])
        trail_opt = trail_col.selectbox(
            "Historical trail (selected sector)", ["Off", "5d", "10d", "21d", "63d"],
            index=2, key="sector_trail_len",
        )
        trail_len = {"Off": 0, "5d": 5, "10d": 10, "21d": 21, "63d": 63}[trail_opt]
        trail_rows = history[-trail_len:] if trail_len and history else None
        plottable, unavailable = plottable_sector_rows(rotation)
        st.plotly_chart(
            sector_quadrant_figure(plottable, selected_sector=selected, trail_rows=trail_rows, height=440),
            width="stretch", theme=None, config={"displaylogo": False},
        )
        if unavailable:
            names = ", ".join(r["sector"] for r in unavailable)
            st.caption(f"Omitted from plot (insufficient history / unavailable): {names}.")
    with right:
        st.session_state["sector_rotation_table_sectors"] = sectors
        st.dataframe(
            sector_display_rows(rotation), hide_index=True, width="stretch", height=440,
            row_height=30, key="sector_rotation_table",
            on_select=lambda: _selected_sector_row("sector_rotation_table"),
            selection_mode="single-row",
        )
        st.caption("Click a row or use the selector below to inspect a sector. "
                   "Ordered by 3m relative strength vs NIFTY 50.")

    st.divider()
    selected = st.selectbox("Inspect sector index and mapped stocks", sectors, key="sector_inspect")
    row = next(r for r in rotation if r["sector"] == selected)
    if latest_chunk and (not history or history[-1].get("sector") != selected):
        history = _sector_history(selected, day, latest_chunk.stat().st_mtime_ns)

    st.caption(
        f"**{selected}** · Quadrant path: "
        f"{row.get('monthly_previous_quadrant') or '—'} (1m) → "
        f"{row.get('weekly_previous_quadrant') or '—'} (1w) → "
        f"{row.get('daily_previous_quadrant') or '—'} (1d) → "
        f"**{row['quadrant']}** · "
        f"Daily trend: {row.get('daily_trend') or 'unavailable'} · "
        f"Weekly trend: {row.get('weekly_trend') or 'unavailable'} · "
        f"Momentum: {row.get('momentum_direction') or 'unavailable'}"
    )

    # Inline breadth metric strip
    b_cols = st.columns(6)
    for col, item in zip(b_cols, breadth_metric_items(row)):
        with col:
            with st.container(border=True):
                st.metric(item["label"], item["value"], delta=item["subtext"], delta_color="off")
    st.caption("Breadth denominators include only dated mapped and ranked stocks with that metric. "
               "These are reviewed index proxies, not official index constituent lists.")

    all_emerging = data.get("emerging_leaders") or []
    sector_emerging = [r for r in all_emerging if r["sector"] == selected]
    t_leaders, t_all, t_emerging, t_hist = st.tabs([
        "Leaders & Highlights",
        "All Constituents",
        f"Emerging Leaders ({len(sector_emerging)})",
        "Historical Rotation",
    ])

    with t_leaders:
        leaders = [r for r in data["sector_leaders"] if r["sector"] == selected]
        st.markdown("**Top five mapped stocks by saved overall score**")
        if leaders:
            st.session_state["sector_leaders_table_symbols"] = [r["symbol"] for r in leaders]
            st.dataframe(
                [{"Sector #": r["sector_rank"], "Symbol": r["symbol"],
                  "Company": r.get("company_name") or "Unavailable",
                  "Score": round(r["overall_score"], 2), "Market #": r["market_rank"],
                  "RS N50 %": round(r["rs_nifty50_3m"], 2) if r.get("rs_nifty50_3m") is not None else None,
                  "RS sector %": round(r["rs_sector_3m"], 2) if r.get("rs_sector_3m") is not None else None,
                  "Daily": r.get("daily_trend"), "Weekly": r.get("weekly_trend"),
                  "Momentum %": round(r["momentum_21d_pct"], 2) if r.get("momentum_21d_pct") is not None else None,
                  "Accumulation": round(r["accumulation_score"], 1) if r.get("accumulation_score") is not None else None,
                  "Day Δ": rank_change_text(r.get("daily_rank_change")),
                  "Week Δ": rank_change_text(r.get("weekly_rank_change"))} for r in leaders],
                hide_index=True, width="stretch", height=215, row_height=31,
                key="sector_leaders_table",
                on_select=lambda: _selected_table_row("sector_leaders_table"),
                selection_mode="single-row",
            )
            _pick_stock(leaders, "sector_stock", "Open stock details")
        else:
            st.caption("No eligible ranked stocks with a verified dated proxy in this index.")
        highlights = [r for r in data["sector_highlights"] if r["sector"] == selected]
        if highlights:
            st.caption(" · ".join(f"**{r['classification']}:** {r['symbol']}" for r in highlights))

    with t_all:
        constituents = sorted(
            (r for r in ranking_rows if r.get("sector_index") == selected
             and r.get("overall_rank") is not None
             and r.get("sector_mapping_status") in (
                 "legacy_direct_index_proxy",
                 "official_2023_taxonomy_with_reviewed_index_proxy")),
            key=lambda r: (r["overall_rank"], r["symbol"]),
        )
        st.caption(f"{len(constituents)} dated mapped and ranked stocks in this sector proxy.")
        _table(constituents, "sector_constituents", height=320)

    with t_emerging:
        show_all = st.checkbox(
            f"Show emerging leaders across all sectors ({len(all_emerging)})",
            value=False, key="emerging_all_sectors",
        )
        target_emerging = all_emerging if show_all else sector_emerging
        if target_emerging:
            st.session_state["sector_emerging_table_symbols"] = [r["symbol"] for r in target_emerging]
            st.dataframe(
                [{"Symbol": r["symbol"], "Sector": r.get("sector"), "Market #": r["overall_rank"],
                  "RS gain %": round(r["rs_nifty50_3m_change"], 2),
                  "Sector RS %": round(r["rs_sector_3m"], 2),
                  "Momentum acceleration %": round(r["momentum_acceleration_pct"], 2)}
                 for r in target_emerging],
                hide_index=True, width="stretch",
                key="sector_emerging_table",
                on_select=lambda: _selected_table_row("sector_emerging_table"),
                selection_mode="single-row",
            )
            st.caption("Select a row to open Stock Details.")
        else:
            st.caption("No fully verified stock met the descriptive emerging criteria at this saved date.")

    with t_hist:
        if history:
            show_accel = st.checkbox("Show RS acceleration %", value=True, key="sector_hist_accel")
            st.markdown("**Historical rotation · last 63 observed sessions**")
            st.plotly_chart(
                sector_history_figure(history, selected, show_acceleration=show_accel, height=290),
                width="stretch", theme=None, config={"displaylogo": False},
            )
            changes = [r for r in history if r.get("quadrant") != "Unavailable"
                       and r.get("quadrant") != r.get("daily_previous_quadrant")]
            if changes:
                st.markdown("**Recent quadrant transitions**")
                st.dataframe(
                    [{"Date": readable_date(r["date"]),
                      "From": r.get("daily_previous_quadrant"),
                      "To": r["quadrant"], "Rank": r.get("sector_rank")}
                     for r in changes[-8:]],
                    hide_index=True, width="stretch",
                )
        else:
            st.caption("No stored historical rotation observations available for this sector.")

    st.caption("Research classifications only; not buy recommendations. "
               "Historical stock leaders exist only on saved ranking dates.")


def _dashboard(rows: list[dict], day: str, daily: list[dict], weekly: list[dict], refresh: dict):
    ranked = ranked_only(rows)
    sector_data, _ = _load_sector_data(day)
    daily_groups = movement_groups(daily) if daily else {"entrants": []}
    counts = quadrant_counts((sector_data or {}).get("sector_rotation") or [])
    total_emerging = len((sector_data or {}).get("emerging_leaders") or [])

    # Market Pulse KPI strip
    p1, p2, p3, p4 = st.columns(4)
    with p1:
        with st.container(border=True):
            st.metric("Ranked universe", f"{len(ranked)} / {len(rows)}",
                      delta=f"Saved {readable_date(day)}", delta_color="off")
    with p2:
        with st.container(border=True):
            balance = (f"{counts['Leading']}L · {counts['Improving']}I · "
                       f"{counts['Weakening']}W · {counts['Lagging']}Lag") if sector_data else "Unavailable"
            st.metric("Sector balance", balance, delta=f"{len(sector_data.get('sector_rotation') or [])} sector proxies" if sector_data else "No snapshot",
                      delta_color="off")
    with p3:
        with st.container(border=True):
            has_daily_cmp = bool(daily and daily_groups.get("comparison_available"))
            st.metric("Daily Top 20 entrants",
                      len(daily_groups["entrants"]) if has_daily_cmp else "Unavailable",
                      delta=(f"vs {readable_date(daily_groups.get('comparison_date'))}" if has_daily_cmp
                             else ("No prior snapshot" if daily else "No daily file")),
                      delta_color="off")
    with p4:
        with st.container(border=True):
            st.metric("Emerging leaders", total_emerging,
                      delta="Verified across all sectors", delta_color="off")

    tab_overview, tab_sectors = st.tabs(["Overview", "Sector Rotation"])
    with tab_overview:
        left, right = st.columns([1.35, 1.0])
        with left:
            st.markdown("**Top 20 stocks**")
            top = ranked[:20]
            _table(top, "dashboard_ranks", height=560)
            with st.expander("Open stock by symbol"):
                _pick_stock(top, "dashboard_stock")
        with right:
            _movement_panel(daily, weekly)
            _sector_snapshot_card(sector_data)

    with tab_sectors:
        _sector_analysis(day, rows, sector_data=sector_data)

    st.divider()
    _quality_panel(rows, day, refresh)


def _screener(rows: list[dict], day: str):
    st.subheader("Stock screener")
    ranked = ranked_only(rows)
    sectors = sorted({r.get("sector") or "Unclassified" for r in ranked})
    categories = sorted({c for r in ranked for c in (r.get("categories") or "").split(" | ") if c})
    trends = sorted({r.get("daily_trend") for r in ranked if r.get("daily_trend")})
    search_column, sort_column = st.columns([3, 1])
    search = search_column.text_input("Search symbol or company", placeholder="e.g. COFORGE")
    sort_by = sort_column.selectbox("Sort", ["Rank", "Score", "Momentum 21d", "Relative strength 3m"])
    with st.expander("Filters · sector, category, daily trend"):
        a, b, c = st.columns(3)
        selected_sectors = a.multiselect("Sector", sectors)
        selected_categories = b.multiselect("Category", categories)
        selected_trends = c.multiselect("Daily trend", trends)
    selected = filter_rankings(rows, search, selected_sectors, selected_categories,
                               selected_trends, sort_by)
    st.caption(f"{len(selected)} of {len(ranked)} ranked stocks · as of {day}. Missing sort values appear last.")
    _table(selected, "screener_ranks", 520)
    st.download_button("Export filtered CSV", csv_bytes(selected),
                       file_name=f"nifty500_discovery_{day}.csv", mime="text/csv",
                       disabled=not selected)
    _pick_stock(selected, "screener_stock")


def _score_figure(row: dict):
    return factor_score_figure(row, FACTOR_NAMES, height=260)


def _factor_panel(row: dict):
    left, right = st.columns([1.05, 1.0])
    with left:
        st.markdown("**Factor scores & weighted points**")
        st.plotly_chart(_score_figure(row), width="stretch", theme=None, config={"displaylogo": False})
        with st.expander("Raw factor breakdown table"):
            contributions = [{"Factor": name.replace("_", " ").title(),
                              "Score / 100": row.get("factor_" + name),
                              "Weighted points": row.get("contribution_" + name)} for name in FACTOR_NAMES]
            st.dataframe(contributions, hide_index=True, width="stretch")
    with right:
        st.markdown("**Why it ranked here**")
        parsed = parse_explanation(row.get("explanation"))
        if parsed["summary_points"]:
            for point in parsed["summary_points"]:
                st.markdown(f"• {point}")
        elif not parsed["metrics"]:
            st.write("No explanation stored")

        pos_col, neg_col = st.columns(2)
        with pos_col:
            with st.container(border=True):
                st.caption("**Positive contributors**")
                st.caption(row.get("positive_contributors") or "Unavailable")
        with neg_col:
            with st.container(border=True):
                st.caption("**Negative contributors**")
                st.caption(row.get("negative_contributors") or "Unavailable")

        if parsed["metrics"]:
            with st.expander(f"Component sub-scores ({len(parsed['metrics'])})"):
                st.dataframe(parsed["metrics"], hide_index=True, width="stretch", height=240, row_height=28)


def _fibonacci_controls() -> tuple[str, bool]:
    c1, c2 = st.columns([1.2, 2.0])
    horizon = c1.selectbox(
        "Fibonacci swing horizon",
        ["short", "medium", "long"],
        format_func=lambda x: {
            "short": "Short · 20 candles (20d / 20w)",
            "medium": "Medium · 60 candles (60d / 60w)",
            "long": "Long · 120 candles (120d / 120w)",
        }[x],
        key="fibonacci_horizon",
    )
    overlay = c2.checkbox(
        "Show Fibonacci overlays on candlestick charts",
        value=False,
        key="fibonacci_overlay",
    )
    return horizon, overlay


def _fibonacci_panel(result: dict | None, horizon: str, file_exists: bool):
    if not file_exists:
        st.caption("No saved Fibonacci calculation for this date. "
                   "Run fibonacci_engine.py for the saved snapshot.")
        return
    if not result or not result.get("timeframes"):
        st.caption("Fibonacci analysis is unavailable for this stock/date because "
                   "price history is missing or unverified.")
        return

    # 6-structure availability & direction matrix
    st.markdown("**All six Fibonacci structures (confirmed swings)**")
    s_cols = st.columns(6)
    for col, item in zip(s_cols, fibonacci_structure_summary(result)):
        with col:
            with st.container(border=True):
                st.caption(f"**{item['label']}**")
                st.write(item["direction"])

    # Nearest references across ALL six structures
    nearest = result.get("nearest") or {}
    sup = format_nearest_level(nearest.get("potential_support"))
    res = format_nearest_level(nearest.get("potential_resistance"))
    n1, n2 = st.columns(2)
    with n1:
        with st.container(border=True):
            st.caption("**Potential technical support reference** (nearest at/below close, all 6 structures)")
            st.metric(sup["detail_text"], sup["price_text"], delta=sup["distance_text"], delta_color="off")
    with n2:
        with st.container(border=True):
            st.caption("**Potential resistance reference** (nearest at/above close, all 6 structures)")
            st.metric(res["detail_text"], res["price_text"], delta=res["distance_text"], delta_color="off")

    # Side-by-side Daily & Weekly tables for selected horizon
    columns = st.columns(2)
    for column, timeframe in zip(columns, ("daily", "weekly")):
        with column:
            item = result["timeframes"].get(timeframe, {}).get(horizon, {})
            st.markdown(f"**{timeframe.title()} · {horizon.title()}**")
            st.caption(fibonacci_anchor_text(item))
            levels = fibonacci_level_rows(result["timeframes"].get(timeframe, {}), horizon)
            if levels:
                st.dataframe(levels, hide_index=True, width="stretch", height=320, row_height=29)
            else:
                st.caption(item.get("status", "Unavailable").replace("_", " ").title())

    # Confluence zones
    zones = result.get("confluence") or []
    st.caption(
        f"Confluence zones: **{len(zones)}** · Daily/weekly overlap: "
        f"**{sum(bool(z.get('daily_weekly')) for z in zones)}**. "
        "Clusters require levels from at least two distinct confirmed swing-anchor pairs "
        "within backend tolerance (0.5% / 0.75%). Zones are price references, not trade signals."
    )
    if zones:
        with st.expander("Review confluence zones"):
            st.dataframe(
                [{"Low ₹": round(z["low"], 2), "High ₹": round(z["high"], 2),
                  "Sources": z["source_count"], "Daily + weekly": z["daily_weekly"],
                  "Periods": ", ".join(z["sources"])} for z in zones],
                hide_index=True, width="stretch", height=240,
            )

    if result.get("last_unresolved_action"):
        st.warning(f"Earlier bars were excluded after unresolved corporate action on "
                   f"{readable_date(result['last_unresolved_action'])}.")
    if result.get("gap_reset"):
        st.caption("A missing trading session reset the comparable swing history.")
    st.caption(
        "Daily uses observed sessions; weekly uses completed ISO weeks (excluding the as-of week). "
        "Weekly pivots become available in the following observed week. "
        "Deterministic extreme-pivot convention; not an Elliott-wave interpretation or buy/sell signal. "
        "All prices use the existing split/bonus adjustment basis and end at this saved date."
    )


def _stock_details(rows: list[dict], day: str, db_mtime: int):
    ranked = ranked_only(rows)
    by_symbol = {r["symbol"]: r for r in ranked}
    if not ranked:
        st.info("No ranked stocks in this snapshot.")
        return

    current = st.session_state.get("selected_symbol")
    if current not in by_symbol:
        current = ranked[0]["symbol"]
    if st.session_state.get("detail_stock_selector") != current:
        st.session_state.detail_stock_selector = current

    # Identity header + synced stock selector
    h_left, h_right = st.columns([2.2, 1.0])
    with h_right:
        symbol = st.selectbox(
            "Stock", list(by_symbol), index=list(by_symbol).index(current),
            format_func=lambda x: f"{x} · {by_symbol[x].get('company_name') or 'Name unavailable'}",
            key="detail_stock_selector", on_change=_detail_changed,
        )
    st.session_state.selected_symbol = symbol
    row = by_symbol[symbol]

    with h_left:
        st.subheader(f"{symbol} · {row.get('company_name') or 'Name unavailable'}")
        cats = category_list(row.get("categories"))
        cat_text = " · ".join(f"`{c}`" for c in cats) if cats else "No category"
        st.caption(
            f"{row.get('sector') or 'Sector unavailable'} · "
            f"Market rank **#{row.get('market_rank') or '—'}** · "
            f"Sector rank **{('#' + str(row['sector_rank'])) if row.get('sector_rank') else 'unavailable'}** · "
            f"Daily trend **{row.get('daily_trend') or 'unavailable'}** · "
            f"Weekly trend **{row.get('weekly_trend') or 'unavailable'}** · "
            f"Snapshot {day}"
        )
        st.markdown(cat_text)

    detail = _detail(symbol, day, row, db_mtime)
    latest_close = detail["daily"][-1]["close"] if detail.get("daily") else None

    # 6-card KPI strip
    k1, k2, k3, k4, k5, k6 = st.columns(6)
    with k1:
        with st.container(border=True):
            st.metric("Overall score", f"{row['overall_score']:.2f} / 100",
                      delta=f"Rank #{row['overall_rank']}", delta_color="off")
    with k2:
        with st.container(border=True):
            st.metric("Latest close", f"₹{latest_close:,.2f}" if latest_close is not None else "Unavailable",
                      delta=readable_date(day), delta_color="off")
    with k3:
        with st.container(border=True):
            st.metric("Day Δ / Week Δ",
                      f"{rank_change_text(row.get('daily_rank_change'))} / {rank_change_text(row.get('weekly_rank_change'))}",
                      delta="↑ improved · ↓ declined", delta_color="off")
    with k4:
        with st.container(border=True):
            st.metric("3m RS vs NIFTY 50",
                      f"{row['rs_nifty50_3m']:+.2f}%" if row.get("rs_nifty50_3m") is not None else "Unavailable")
    with k5:
        with st.container(border=True):
            st.metric("3m RS vs sector",
                      f"{row['rs_sector_3m']:+.2f}%" if row.get("rs_sector_3m") is not None else "Unavailable")
    with k6:
        with st.container(border=True):
            st.metric("Score coverage",
                      f"{row['score_coverage_pct']:.1f}%" if row.get("score_coverage_pct") is not None else "Unavailable")

    # Load Fibonacci snapshot once
    fib_path = Path(__file__).resolve().parent / "data" / "fibonacci" / day / "analysis.parquet"
    fib_exists = fib_path.is_file()
    fib_result = _fibonacci(symbol, day, fib_path.stat().st_mtime_ns) if fib_exists else None
    has_fib = bool(fib_result and fib_result.get("timeframes"))

    horizon = "short"
    overlay = False
    daily_fib: list[dict] = []
    weekly_fib: list[dict] = []

    if detail.get("daily"):
        if has_fib:
            horizon, overlay = _fibonacci_controls()
            if overlay:
                daily_fib = (fib_result["timeframes"].get("daily", {}).get(horizon, {}) or {}).get("levels", [])
                weekly_fib = (fib_result["timeframes"].get("weekly", {}).get(horizon, {}) or {}).get("levels", [])

        c_daily, c_weekly, c_rs = st.tabs(["Daily Chart", "Weekly Chart", "Relative Strength"])
        with c_daily:
            st.caption("Prices and volume are adjusted for reliable splits/bonuses using the existing backend. "
                       "Missing delivery remains blank.")
            st.plotly_chart(daily_figure(detail["daily"], daily_fib), width="stretch",
                            theme=None, config={"displaylogo": False})
        with c_weekly:
            st.caption("The ranking week is excluded, matching the existing weekly calculation rule.")
            st.plotly_chart(weekly_figure(detail["weekly"], weekly_fib), width="stretch",
                            theme=None, config={"displaylogo": False})
        with c_rs:
            st.caption("Excess price return on exact matching stock/index dates. "
                       "Sector is a reviewed index proxy where available; missing values are gaps.")
            st.plotly_chart(relative_strength_figure(detail["relative_strength"], detail.get("sector_index")),
                            width="stretch", theme=None, config={"displaylogo": False})
    else:
        st.warning("No matching completed EQ bars for the saved ranking date.")

    # Below-the-fold research tabs
    notes_count = len(detail.get("warnings") or []) + (1 if row.get("missing_components") else 0)
    t_factors, t_fib, t_notes = st.tabs([
        "Ranking & Factors",
        "Fibonacci & Confluence",
        f"Data Notes ({notes_count})",
    ])
    with t_factors:
        _factor_panel(row)
    with t_fib:
        _fibonacci_panel(fib_result, horizon, fib_exists)
    with t_notes:
        if row.get("missing_components"):
            st.info(f"Missing factor inputs: {row['missing_components']}")
        for warning in detail.get("warnings") or []:
            st.caption(f"Data note: {warning}")
        if notes_count == 0:
            st.caption("No data warnings or missing factor inputs recorded for this snapshot.")


def main():
    st.set_page_config(page_title="NIFTY 500 / All NSE Discovery", page_icon="📈", layout="wide",
                       initial_sidebar_state="expanded")
    if "universe" not in st.session_state:
        st.session_state.universe = "n500"
    universe_label = "NIFTY 500 / All NSE · Stock Discovery" if st.session_state.universe == "nse_all_eq" else "NIFTY 500 · Stock Discovery"
    st.title(universe_label)
    snapshots = available_snapshots(universe=st.session_state.universe)
    if not snapshots:
        st.error("No saved ranking Parquet snapshot found under data/ranking_history or data/rankings_phase62.")
        st.stop()
    if "nav_page" not in st.session_state:
        st.session_state.nav_page = "Dashboard"
    st.sidebar.title("Navigate")
    for name in ("Dashboard", "Stock Screener", "Stock Details"):
        if st.sidebar.button(name, width="stretch",
                             type="primary" if st.session_state.nav_page == name else "secondary"):
            st.session_state.nav_page = name
            st.rerun()
    st.sidebar.selectbox("Universe", ["n500", "nse_all_eq"],
                         format_func=lambda v: "NIFTY 500" if v == "n500" else "All NSE EQ",
                         key="universe")
    refresh = refresh_metadata()
    if st.sidebar.button("Refresh Data", width="stretch", disabled=refresh["running"]):
        base = Path(__file__).resolve().parent
        log = base / "data" / "refresh" / "manual_stdout.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("ab") as handle:
            subprocess.Popen([sys.executable, str(base / "daily_refresh.py")], cwd=base,
                             stdin=subprocess.DEVNULL, stdout=handle, stderr=subprocess.STDOUT,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        st.sidebar.success("End-of-day refresh started. Reopen this page to see its logged result.")
    if refresh["running"]:
        st.sidebar.info("Refresh in progress")
    universe = st.session_state.universe
    day = st.sidebar.selectbox("Saved ranking date", snapshots)
    st.sidebar.caption("Local research; no orders or broker connection. Refresh updates local data.")
    path = snapshot_path(day, universe=universe)
    rows = _rankings(day, universe, path.stat().st_mtime_ns)
    movement_folder = Path(__file__).resolve().parent / "data" / "ranking_history" / day / universe
    daily_file = movement_folder / "daily_movement.parquet"
    weekly_file = movement_folder / "weekly_movement.parquet"
    daily = _movements(day, "daily", universe, daily_file.stat().st_mtime_ns if daily_file.exists() else 0)
    weekly = _movements(day, "weekly", universe, weekly_file.stat().st_mtime_ns if weekly_file.exists() else 0)
    rows = attach_movements(rows, daily, weekly)
    db_path = Path(__file__).resolve().parent / "data" / "nifty500.duckdb"
    db_mtime = db_path.stat().st_mtime_ns
    dates = _freshness(day, db_mtime)
    _freshness_panel(day, dates, snapshots[0], refresh)
    page = st.session_state.nav_page
    if page == "Dashboard":
        _dashboard(rows, day, daily, weekly, refresh)
    elif page == "Stock Screener":
        _screener(rows, day)
    else:
        _stock_details(rows, day, db_mtime)


if __name__ == "__main__":
    main()

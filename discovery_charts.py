"""Plotly chart builders for stored stock history; no market calculations here."""
from __future__ import annotations

import plotly.graph_objects as go
from plotly.subplots import make_subplots

UP = "#39b89a"
DOWN = "#e57474"
EMA20 = "#66c5ff"
EMA50 = "#f5ba69"
EMA200 = "#ae9cff"

QUADRANT_COLORS = {
    "Leading": "#39b89a",
    "Improving": "#66c5ff",
    "Weakening": "#f5ba69",
    "Lagging": "#e57474",
    "Unavailable": "#7b8794",
}

FACTOR_MAX_WEIGHTS = {
    "trend": 25.0,
    "relative_strength": 25.0,
    "momentum": 20.0,
    "accumulation": 15.0,
    "structure_volatility": 15.0,
}


def _style(fig, height: int):
    fig.update_layout(template="plotly_dark", height=height, margin=dict(l=6, r=10, t=26, b=8),
                      paper_bgcolor="#0e1117", plot_bgcolor="#0e1117",
                      legend=dict(orientation="h", y=1.02, x=0, font=dict(size=11)),
                      hovermode="x unified", xaxis_rangeslider_visible=False)
    fig.update_xaxes(showgrid=False, rangeslider_visible=False)
    fig.update_yaxes(gridcolor="#28313d", zeroline=False)
    return fig


def _add_fibonacci_lines(fig, fibonacci_levels: list[dict] | None, row: int | None = None, col: int | None = None):
    for level in fibonacci_levels or []:
        price = level.get("price")
        if price is None:
            continue
        is_ret = level.get("kind") == "retracement"
        color = "#d6c08a" if is_ret else "#a6d6b3"
        ratio = level.get("ratio")
        label = f"{ratio * 100:.1f}% · ₹{price:,.2f}" if ratio is not None else f"₹{price:,.2f}"
        kwargs = dict(
            y=price, line_dash="dot", line_color=color, opacity=0.65,
            annotation_text=label, annotation_position="top right",
            annotation_font=dict(size=10, color=color),
        )
        if row is not None and col is not None:
            kwargs.update(row=row, col=col)
        fig.add_hline(**kwargs)


def daily_figure(rows: list[dict], fibonacci_levels: list[dict] | None = None, height: int = 620):
    rows = rows[-252:]
    fig = make_subplots(rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.035,
                        row_heights=[0.59, 0.18, 0.23], specs=[[{}], [{}], [{"secondary_y": True}]])
    x = [r["date"] for r in rows]
    fig.add_trace(go.Candlestick(x=x, open=[r["open"] for r in rows],
                                 high=[r["high"] for r in rows], low=[r["low"] for r in rows],
                                 close=[r["close"] for r in rows], name="Daily OHLC",
                                 increasing_line_color=UP, decreasing_line_color=DOWN), row=1, col=1)
    for period, color in ((20, EMA20), (50, EMA50), (200, EMA200)):
        fig.add_trace(go.Scatter(x=x, y=[r.get(f"ema{period}") for r in rows],
                                 mode="lines", name=f"EMA {period}", line=dict(color=color, width=1.5)),
                      row=1, col=1)
    _add_fibonacci_lines(fig, fibonacci_levels, row=1, col=1)
    fig.add_trace(go.Scatter(x=x, y=[r.get("rsi14") for r in rows], name="RSI 14",
                             line=dict(color="#d5a5ef", width=1.5)), row=2, col=1)
    fig.add_hline(y=70, line_dash="dot", line_color="#646e7a", row=2, col=1)
    fig.add_hline(y=30, line_dash="dot", line_color="#646e7a", row=2, col=1)
    colors = [UP if r["close"] >= r["open"] else DOWN for r in rows]
    fig.add_trace(go.Bar(x=x, y=[r["volume"] for r in rows], name="Volume",
                         marker_color=colors, opacity=0.7), row=3, col=1, secondary_y=False)
    fig.add_trace(go.Scatter(x=x, y=[r.get("delivery_pct") for r in rows],
                             name="Delivery %", line=dict(color="#f5ba69", width=1.5)),
                  row=3, col=1, secondary_y=True)
    fig.update_yaxes(title_text="₹", row=1, col=1)
    fig.update_yaxes(title_text="RSI", range=[0, 100], row=2, col=1)
    fig.update_yaxes(title_text="Volume", row=3, col=1, secondary_y=False)
    fig.update_yaxes(title_text="Delivery %", range=[0, 100], row=3, col=1, secondary_y=True)
    return _style(fig, height)


def weekly_figure(rows: list[dict], fibonacci_levels: list[dict] | None = None, height: int = 440):
    rows = rows[-104:]
    fig = go.Figure()
    x = [r["date"] for r in rows]
    fig.add_trace(go.Candlestick(x=x, open=[r["open"] for r in rows],
                                 high=[r["high"] for r in rows], low=[r["low"] for r in rows],
                                 close=[r["close"] for r in rows], name="Completed week",
                                 increasing_line_color=UP, decreasing_line_color=DOWN))
    _add_fibonacci_lines(fig, fibonacci_levels)
    for period, color in ((10, EMA20), (20, EMA50), (40, EMA200)):
        fig.add_trace(go.Scatter(x=x, y=[r.get(f"ema{period}") for r in rows],
                                 name=f"Weekly EMA {period}", line=dict(color=color, width=1.5)))
    fig.update_yaxes(title_text="₹")
    return _style(fig, height)


def relative_strength_figure(rows: list[dict], sector_index: str | None, height: int = 360):
    rows = rows[-252:]
    fig = go.Figure()
    x = [r["date"] for r in rows]
    fig.add_trace(go.Scatter(x=x, y=[r.get("nifty50") for r in rows], name="vs NIFTY 50",
                             line=dict(color=EMA20, width=2)))
    if sector_index:
        fig.add_trace(go.Scatter(x=x, y=[r.get("sector") for r in rows],
                                 name=f"vs {sector_index}", line=dict(color=EMA50, width=2)))
    fig.add_hline(y=0, line_dash="dot", line_color="#646e7a")
    fig.update_yaxes(title_text="63-session price-relative return %")
    return _style(fig, height)


def factor_score_figure(row: dict, factor_names: tuple[str, ...], height: int = 260):
    names = [name.replace("_", " ").title() for name in factor_names]
    values = [row.get("factor_" + name) for name in factor_names]
    labels = []
    hover = []
    for name, label, val in zip(factor_names, names, values):
        pts = row.get("contribution_" + name)
        max_w = FACTOR_MAX_WEIGHTS.get(name)
        if val is None:
            labels.append("—")
            hover.append(f"{label}: Unavailable")
        elif pts is not None and max_w is not None:
            labels.append(f"{val:.1f}  ({pts:.1f}/{max_w:.0f} pts)")
            hover.append(f"{label}<br>Score: {val:.2f} / 100<br>Weighted: {pts:.2f} / {max_w:.0f} pts")
        elif pts is not None:
            labels.append(f"{val:.1f}  ({pts:.1f} pts)")
            hover.append(f"{label}<br>Score: {val:.2f} / 100<br>Weighted: {pts:.2f} pts")
        else:
            labels.append(f"{val:.1f}")
            hover.append(f"{label}<br>Score: {val:.2f} / 100")

    fig = go.Figure(go.Bar(
        x=values, y=names, orientation="h", marker_color=EMA20,
        text=labels, textposition="auto", hovertext=hover, hoverinfo="text",
    ))
    fig.update_layout(
        template="plotly_dark", height=height, margin=dict(l=6, r=14, t=8, b=28),
        xaxis=dict(range=[0, 108], title="Factor score / 100", gridcolor="#28313d"),
        yaxis=dict(autorange="reversed"),
        paper_bgcolor="#0e1117", plot_bgcolor="#0e1117",
    )
    return fig


def sector_quadrant_figure(rotation_rows: list[dict], selected_sector: str | None = None,
                           trail_rows: list[dict] | None = None, height: int = 460):
    """Four-quadrant scatter plot of 3m RS vs NIFTY 50 and relative acceleration."""
    fig = go.Figure()
    plottable = [r for r in rotation_rows
                 if r.get("quadrant") != "Unavailable"
                 and r.get("rs_nifty50_3m_pct") is not None
                 and r.get("relative_acceleration_pct") is not None]

    xs = [float(r["rs_nifty50_3m_pct"]) for r in plottable]
    ys = [float(r["relative_acceleration_pct"]) for r in plottable]
    valid_trail = [r for r in (trail_rows or [])
                   if r.get("rs_nifty50_3m_pct") is not None
                   and r.get("relative_acceleration_pct") is not None]
    xs.extend(float(r["rs_nifty50_3m_pct"]) for r in valid_trail)
    ys.extend(float(r["relative_acceleration_pct"]) for r in valid_trail)

    max_x = max([abs(v) for v in xs], default=10.0)
    max_y = max([abs(v) for v in ys], default=10.0)
    pad_x = max(max_x * 1.18, 5.0)
    pad_y = max(max_y * 1.18, 5.0)

    # Subtle quadrant background shading
    shapes = [
        dict(type="rect", x0=0, x1=pad_x, y0=0, y1=pad_y, fillcolor="rgba(57,184,154,0.06)", line_width=0, layer="below"),
        dict(type="rect", x0=-pad_x, x1=0, y0=0, y1=pad_y, fillcolor="rgba(102,197,255,0.06)", line_width=0, layer="below"),
        dict(type="rect", x0=0, x1=pad_x, y0=-pad_y, y1=0, fillcolor="rgba(245,186,105,0.06)", line_width=0, layer="below"),
        dict(type="rect", x0=-pad_x, x1=0, y0=-pad_y, y1=0, fillcolor="rgba(229,116,116,0.06)", line_width=0, layer="below"),
    ]
    fig.update_layout(shapes=shapes)
    fig.add_vline(x=0, line_dash="dash", line_color="#646e7a", line_width=1)
    fig.add_hline(y=0, line_dash="dash", line_color="#646e7a", line_width=1)

    for text, ax, ay, xanchor, yanchor, color in (
        ("LEADING", pad_x * 0.96, pad_y * 0.95, "right", "top", "#39b89a"),
        ("IMPROVING", -pad_x * 0.96, pad_y * 0.95, "left", "top", "#66c5ff"),
        ("WEAKENING", pad_x * 0.96, -pad_y * 0.95, "right", "bottom", "#f5ba69"),
        ("LAGGING", -pad_x * 0.96, -pad_y * 0.95, "left", "bottom", "#e57474"),
    ):
        fig.add_annotation(x=ax, y=ay, text=text, showarrow=False,
                           xanchor=xanchor, yanchor=yanchor,
                           font=dict(size=10, color=color), opacity=0.75)

    # Optional historical trail for selected sector
    if selected_sector and len(valid_trail) >= 2:
        fig.add_trace(go.Scatter(
            x=[r["rs_nifty50_3m_pct"] for r in valid_trail],
            y=[r["relative_acceleration_pct"] for r in valid_trail],
            mode="lines+markers",
            name=f"{selected_sector} trail",
            line=dict(color="#ffffff", width=1.6, dash="dot"),
            marker=dict(size=4, color="#cfd8dc", opacity=0.75),
            text=[f"{r['date']}<br>RS: {r['rs_nifty50_3m_pct']:+.2f}%<br>Accel: {r['relative_acceleration_pct']:+.2f}%<br>Quadrant: {r.get('quadrant')}"
                  for r in valid_trail],
            hoverinfo="text",
            showlegend=False,
        ))

    # Plot sectors grouped by quadrant
    for quadrant in ("Leading", "Improving", "Weakening", "Lagging"):
        group = [r for r in plottable if r.get("quadrant") == quadrant]
        if not group:
            continue
        is_sel = [r["sector"] == selected_sector for r in group]
        sizes = [15 if s else 10 for s in is_sel]
        line_widths = [2.2 if s else 0.8 for s in is_sel]
        short_labels = [r["sector"].replace("Nifty ", "").replace(" Index", "") for r in group]
        hover = [
            f"<b>{r['sector']}</b> (#{r.get('sector_rank') or '—'})<br>"
            f"Quadrant: {r.get('quadrant')}<br>"
            f"3m RS vs N50: {r['rs_nifty50_3m_pct']:+.2f}%<br>"
            f"RS acceleration: {r['relative_acceleration_pct']:+.2f}%<br>"
            f"1m / 3m / 6m: {r.get('one_month_pct') if r.get('one_month_pct') is not None else '—'}% / "
            f"{r.get('three_month_pct') if r.get('three_month_pct') is not None else '—'}% / "
            f"{r.get('six_month_pct') if r.get('six_month_pct') is not None else '—'}%"
            for r in group
        ]
        fig.add_trace(go.Scatter(
            x=[r["rs_nifty50_3m_pct"] for r in group],
            y=[r["relative_acceleration_pct"] for r in group],
            mode="markers+text",
            name=quadrant,
            text=short_labels,
            textposition="top center",
            textfont=dict(size=10, color="#e6edf3"),
            marker=dict(
                size=sizes,
                color=QUADRANT_COLORS[quadrant],
                line=dict(color="#ffffff", width=line_widths),
            ),
            hovertext=hover,
            hoverinfo="text",
        ))

    fig.update_layout(
        template="plotly_dark", height=height, margin=dict(l=10, r=10, t=28, b=34),
        paper_bgcolor="#0e1117", plot_bgcolor="#0e1117",
        legend=dict(orientation="h", y=1.04, x=0, font=dict(size=11)),
        hovermode="closest",
        xaxis=dict(title="3m RS vs NIFTY 50 (%)", range=[-pad_x, pad_x], gridcolor="#202833", zeroline=False),
        yaxis=dict(title="RS Acceleration (%)", range=[-pad_y, pad_y], gridcolor="#202833", zeroline=False),
    )
    return fig


def sector_history_figure(history_rows: list[dict], sector_name: str,
                          show_acceleration: bool = True, height: int = 290):
    """Plot stored 63-session sector relative strength and optional acceleration."""
    fig = go.Figure()
    x = [r["date"] for r in history_rows]
    fig.add_trace(go.Scatter(
        x=x, y=[r.get("rs_nifty50_3m_pct") for r in history_rows],
        name=f"{sector_name} · 3m RS vs N50 %",
        line=dict(color=EMA20, width=2),
    ))
    if show_acceleration:
        fig.add_trace(go.Scatter(
            x=x, y=[r.get("relative_acceleration_pct") for r in history_rows],
            name="RS acceleration %",
            line=dict(color=EMA50, width=1.6, dash="dot"),
        ))
    fig.add_hline(y=0, line_dash="dot", line_color="#646e7a")
    fig.update_yaxes(title_text="%")
    return _style(fig, height)

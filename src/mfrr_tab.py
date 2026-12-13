"""mFRR balancing market tab (MARI price, spread vs day-ahead, offered bids)."""

import logging

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

import mfrr_store
import price_store
from data_loader import _get_entsoe_key, _sanitize

logger = logging.getLogger(__name__)

UP_COLOR = "#2ca02c"
DOWN_COLOR = "#d62728"
MFRR_COLOR = "#ff7f0e"
DA_COLOR = "#1f77b4"

_AGG_RULES = {"15 min": None, "hourly": "1h", "daily": "D", "monthly": "MS"}


# --------------------------------------------------------------------------- #
# Data
# --------------------------------------------------------------------------- #

@st.cache_data(show_spinner=False)
def load_mfrr_data(start_date, end_date, country):
    """15-min frame (tz-naive local index) with mFRR price, day-ahead price,
    spread and offered bids for one zone. None when nothing is available.

    Days held in ``data/mfrr/`` are read locally; days newer than the store
    are fetched from ENTSO-E (not saved).
    """
    zone = price_store.COUNTRY_ZONE.get(country, "ES")
    start = max(pd.Timestamp(start_date).normalize(), mfrr_store.STORE_START)
    end = pd.Timestamp(end_date).normalize()
    today = pd.Timestamp.now(tz=mfrr_store.LOCAL_TZ).tz_localize(None).normalize()
    end = min(end, today)
    if start > end:
        return None

    parts, sources = [], []
    cov = mfrr_store.coverage_end()
    if cov is not None and start <= cov:
        df = mfrr_store.read_range(start, min(end, cov))
        if not df.empty:
            parts.append(df)
            sources.append("Local store (ENTSO-E)")

    first_missing = cov + pd.Timedelta(days=1) if cov is not None else start
    if end >= first_missing:
        key = _get_entsoe_key()
        if key:
            try:
                df = mfrr_store.fetch_entsoe(key, max(start, first_missing), end, zones=(zone,))
                if not df.empty:
                    parts.append(df)
                    sources.append("ENTSO-E API")
            except Exception as e:  # keep whatever the store gave
                logger.warning("mFRR live fetch failed: %s", _sanitize(e))

    if not parts:
        return None
    raw = pd.concat(parts).sort_index()
    raw = raw[~raw.index.duplicated(keep="last")]
    df = pd.DataFrame({
        "mfrr_price": raw[f"{zone}_price"],
        "offered_up": raw[f"{zone}_offered_up"],
        "offered_down": raw[f"{zone}_offered_down"],
    })
    # 0 MW offered in both directions is a not-yet-published placeholder
    # (or a publication gap), not a real market state.
    placeholder = (df["offered_up"] == 0) & (df["offered_down"] == 0)
    df.loc[placeholder, ["offered_up", "offered_down"]] = np.nan
    df = df.dropna(how="all")
    if df.empty:
        return None

    # Day-ahead price on the same 15-min grid (hourly before Oct 2025:
    # the hourly price applies to its four quarter-hours).
    da = price_store.read_range(start, end)
    if not da.empty and zone in da:
        da_zone = da[zone].dropna().sort_index()
        df["da_price"] = da_zone.reindex(
            df.index, method="ffill", tolerance=pd.Timedelta(minutes=59)
        )
    else:
        df["da_price"] = np.nan
    df["spread"] = df["mfrr_price"] - df["da_price"]

    df.index = df.index.tz_convert(mfrr_store.LOCAL_TZ).tz_localize(None)
    df.index.name = "datetime"
    df = df[["mfrr_price", "da_price", "spread", "offered_up", "offered_down"]]
    df.attrs["source"] = " + ".join(sources)
    return df


def _aggregate(df, aggregation):
    rule = _AGG_RULES[aggregation]
    return df if rule is None else df.resample(rule).mean().dropna(how="all")


# --------------------------------------------------------------------------- #
# Views
# --------------------------------------------------------------------------- #

def _render_kpis(df):
    priced = df.dropna(subset=["mfrr_price"])
    with_spread = df.dropna(subset=["spread"])
    n = len(with_spread)
    up_share = (with_spread["spread"] > 0).mean() * 100 if n else np.nan
    down_share = (with_spread["spread"] < 0).mean() * 100 if n else np.nan
    neg_share = (priced["mfrr_price"] < 0).mean() * 100 if len(priced) else np.nan

    def fmt(v, unit):
        return "n/a" if pd.isna(v) else f"{v:,.1f}{unit}"

    r1 = st.columns(4)
    r1[0].metric("Avg mFRR price", fmt(priced["mfrr_price"].mean(), " €/MWh"),
                 help="Average MARI cross-border marginal price for the zone (ENTSO-E 17.1.F, A60).")
    r1[1].metric("Avg day-ahead price", fmt(with_spread["da_price"].mean(), " €/MWh"),
                 help="Day-ahead price over the same quarter-hours that have an mFRR price.")
    r1[2].metric("Avg spread mFRR − DA", fmt(with_spread["spread"].mean(), " €/MWh"),
                 help="Positive: balancing energy dearer than day-ahead (system mostly short).")
    r1[3].metric("Negative mFRR prices", fmt(neg_share, " %"),
                 help="Share of quarter-hours with an mFRR price below zero.")

    r2 = st.columns(4)
    r2[0].metric("Upward signal", fmt(up_share, " %"),
                 help="Share of quarter-hours with mFRR price above day-ahead: the system was paying for upward regulation.")
    r2[1].metric("Downward signal", fmt(down_share, " %"),
                 help="Share of quarter-hours with mFRR price below day-ahead: the system was paying for downward regulation.")
    r2[2].metric("Avg offered up", fmt(df["offered_up"].mean(), " MW"),
                 help="Average upward mFRR energy offered by BSPs (ENTSO-E 12.3.E).")
    r2[3].metric("Avg offered down", fmt(df["offered_down"].mean(), " MW"),
                 help="Average downward mFRR energy offered by BSPs (ENTSO-E 12.3.E).")


def _price_spread_figure(df, aggregation, country):
    agg = _aggregate(df[["mfrr_price", "da_price", "spread"]], aggregation)
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.06,
                        row_heights=[0.65, 0.35])
    fig.add_trace(go.Scatter(x=agg.index, y=agg["mfrr_price"], name="mFRR (MARI)",
                             mode="lines", line=dict(color=MFRR_COLOR, width=1.5)), row=1, col=1)
    fig.add_trace(go.Scatter(x=agg.index, y=agg["da_price"], name="Day-ahead",
                             mode="lines", line=dict(color=DA_COLOR, width=1.5)), row=1, col=1)
    colors = np.where(agg["spread"] >= 0, UP_COLOR, DOWN_COLOR)
    fig.add_trace(go.Bar(x=agg.index, y=agg["spread"], name="Spread mFRR − DA",
                         marker_color=colors, showlegend=False,
                         hovertemplate="Spread: %{y:.2f} €/MWh<extra></extra>"), row=2, col=1)
    fig.update_yaxes(title_text="€/MWh", row=1, col=1)
    fig.update_yaxes(title_text="Spread €/MWh", row=2, col=1)
    fig.update_layout(
        hovermode="x unified", bargap=0, height=540, margin=dict(t=30),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    return fig


def _heatmap_figure(df, metric):
    data = df.dropna(subset=["mfrr_price"]).copy()
    if data.empty:
        return None
    span_days = (data.index.max() - data.index.min()).days
    if span_days >= 62:
        data["col"] = data.index.to_period("M").astype(str)
        col_title = "Month"
    else:
        data["col"] = data.index.strftime("%Y-%m-%d")
        col_title = "Day"
    data["hour"] = data.index.hour

    if metric == "Average spread (€/MWh)":
        grid = data.pivot_table(index="hour", columns="col", values="spread", aggfunc="mean")
        kwargs = dict(colorscale="RdYlGn", zmid=0, colorbar=dict(title="€/MWh"))
        fmt = ".1f"
    elif metric == "Upward signal (% of QHs)":
        data["up"] = np.where(data["spread"].notna(), (data["spread"] > 0) * 100.0, np.nan)
        grid = data.pivot_table(index="hour", columns="col", values="up", aggfunc="mean")
        kwargs = dict(colorscale="RdYlGn", zmin=0, zmax=100, zmid=50, colorbar=dict(title="%"))
        fmt = ".0f"
    else:
        grid = data.pivot_table(index="hour", columns="col", values="mfrr_price", aggfunc="mean")
        kwargs = dict(colorscale="Viridis", colorbar=dict(title="€/MWh"))
        fmt = ".1f"

    fig = go.Figure(go.Heatmap(
        z=grid.values, x=grid.columns, y=grid.index, **kwargs,
        hovertemplate=f"{col_title} %{{x}}<br>Hour %{{y}}:00<br>%{{z:{fmt}}}<extra></extra>",
    ))
    fig.update_layout(
        xaxis_title=col_title, yaxis_title="Hour (local)",
        yaxis=dict(autorange="reversed", dtick=2), height=500, margin=dict(t=30),
    )
    return fig


def _spread_histogram_figure(df):
    spread = df["spread"].dropna()
    if spread.empty:
        return None, 0
    lo, hi = np.percentile(spread, [1, 99])
    lo, hi = np.floor(lo / 10) * 10, np.ceil(hi / 10) * 10
    if hi <= lo:
        hi = lo + 10
    clipped = spread.clip(lo, hi)
    edges = np.arange(lo, hi + 10, 10)
    counts, edges = np.histogram(clipped, bins=edges)
    hours = counts * 0.25  # one quarter-hour per sample
    centers = (edges[:-1] + edges[1:]) / 2
    colors = np.where(centers >= 0, UP_COLOR, DOWN_COLOR)
    fig = go.Figure(go.Bar(
        x=centers, y=hours, width=np.diff(edges), marker_color=colors,
        customdata=np.stack([edges[:-1], edges[1:]], axis=1),
        hovertemplate="[%{customdata[0]:.0f}, %{customdata[1]:.0f}) €/MWh<br>%{y:.1f} h<extra></extra>",
    ))
    fig.add_vline(x=0, line=dict(color="#888", dash="dash"))
    fig.update_layout(
        xaxis_title="Spread mFRR − DA (€/MWh)", yaxis_title="Hours", bargap=0.05, height=400,
        margin=dict(t=30),
    )
    n_clipped = int(((spread < lo) | (spread > hi)).sum())
    return fig, n_clipped


def _offered_figures(df, aggregation):
    agg = _aggregate(df[["offered_up", "offered_down"]], aggregation)
    ts = go.Figure()
    ts.add_trace(go.Scatter(x=agg.index, y=agg["offered_up"], name="Offered up",
                            mode="lines", line=dict(color=UP_COLOR, width=1.5)))
    ts.add_trace(go.Scatter(x=agg.index, y=agg["offered_down"], name="Offered down",
                            mode="lines", line=dict(color=DOWN_COLOR, width=1.5)))
    ts.update_layout(yaxis_title="MW", hovermode="x unified", height=400, margin=dict(t=30),
                     legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1))

    prof = df[["offered_up", "offered_down"]].groupby(df.index.hour).mean()
    hp = go.Figure()
    hp.add_trace(go.Scatter(x=prof.index, y=prof["offered_up"], name="Offered up",
                            mode="lines+markers", line=dict(color=UP_COLOR)))
    hp.add_trace(go.Scatter(x=prof.index, y=prof["offered_down"], name="Offered down",
                            mode="lines+markers", line=dict(color=DOWN_COLOR)))
    hp.update_layout(xaxis_title="Hour (local)", yaxis_title="MW", xaxis=dict(dtick=2),
                     hovermode="x unified", height=400, margin=dict(t=30),
                     legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1))
    return ts, hp


_HELP_PRICE_SPREAD = (
    "**Top:** MARI mFRR price (orange) and day-ahead price (blue), averaged at the chosen aggregation.  \n"
    "**Bottom:** spread = mFRR − day-ahead.\n\n"
    "- **Green bar** (mFRR above DA): balancing energy was dearer than the spot market, "
    "so the system was mostly **short** and buying **upward** energy.\n"
    "- **Red bar** (mFRR below DA): the system was mostly **long** and buying **downward** energy.\n\n"
    "Long runs of one colour show a persistent imbalance; tall bars show stressed periods. "
    "Real MARI extremes (−1,000 / +10,000 €/MWh) can dominate daily or monthly averages: "
    "switch to *15 min* to see them."
)

_HELP_HEATMAP = {
    "Average spread (€/MWh)": (
        "Each cell is the **average mFRR − DA spread** for that hour of the day (local time) "
        "in that month (or day, for periods under two months).\n\n"
        "- **Green:** upward energy dearer than DA, so the system tends to be short at that hour.\n"
        "- **Red:** downward, so the system tends to be long (typical of midday solar surplus).\n\n"
        "Horizontal bands that repeat across months are structural patterns (e.g. the evening ramp). "
        "One extreme quarter-hour can colour a whole cell: check *Upward signal* to confirm."
    ),
    "Upward signal (% of QHs)": (
        "Share of the quarter-hours in each cell where the mFRR price was **above** day-ahead.\n\n"
        "- **Above 50% (green):** that hour leans upward (system short).\n"
        "- **Below 50% (red):** that hour leans downward (system long).\n\n"
        "Unlike the average spread, it counts how often, not by how much, so extreme prices do not distort it."
    ),
    "Average mFRR price (€/MWh)": (
        "**Average MARI price** for each hour of the day (local time) and month (or day).\n\n"
        "Shows when balancing energy is expensive or cheap in absolute terms, independently of day-ahead. "
        "Bright cells are the hours where activated upward energy paid most; dark cells are where "
        "downward energy was cheapest. Extreme prices can lift single cells."
    ),
}

_HELP_HISTOGRAM = (
    "How many **hours** the mFRR − DA spread fell into each 10 €/MWh bin.\n\n"
    "- Bars **right of the dashed zero line (green)** are upward hours; **left (red)** are downward hours.\n"
    "- A **narrow peak near zero** means mFRR tracked day-ahead closely (little extra value in balancing).\n"
    "- **Wide or fat tails** mean large and frequent deviations: more risk for imbalanced positions "
    "and more opportunity for flexible assets.\n\n"
    "The outermost bins also collect the 1% most extreme quarter-hours on each side."
)

_HELP_OFFERED_TS = (
    "Average **MW of mFRR energy bids offered** by balancing service providers, per direction "
    "(ENTSO-E 12.3.E).\n\n"
    "More offered volume means a deeper market, which usually dampens price spikes; a drop in one "
    "direction makes that side more exposed to extreme prices.\n\n"
    "This is **offered**, not activated volume. Recent days that are not yet published appear as gaps."
)

_HELP_OFFERED_PROFILE = (
    "Average offered MW for each **hour of the day** (local time) over the whole selected period.\n\n"
    "Shows when providers make mFRR flexibility available. Hours with less offered volume are thinner, "
    "and prices there are more likely to spike. Compare with the heatmap to see whether thin hours "
    "match the hours with the largest spreads."
)


def _chart_title(title, help_text):
    st.markdown(f"**{title}**", help=help_text)


def _source_caption(df):
    st.markdown(
        f"<div style='font-size:0.65rem;color:#888;margin-top:-0.5rem;margin-bottom:0.5rem;'>"
        f"Source: {df.attrs.get('source', 'n/a')}</div>",
        unsafe_allow_html=True,
    )


# --------------------------------------------------------------------------- #
# Tab
# --------------------------------------------------------------------------- #

def render_mfrr_tab():
    st.subheader(
        "🔁 mFRR Balancing Market",
        help="Manual frequency restoration reserve (mFRR) energy, cleared on the European MARI platform.",
    )

    if not st.session_state.get("data_submitted", False):
        st.info("Select a date range and country above and click 'Load Data'.")
        return

    start = st.session_state.submitted_start_date
    end = st.session_state.submitted_end_date
    country = st.session_state.submitted_country
    zone = price_store.COUNTRY_ZONE.get(country, "ES")
    mari_start = mfrr_store.MARI_START[zone]

    with st.expander("ℹ️ How to read this tab"):
        st.markdown(
            f"""
- **mFRR price** is the MARI cross-border marginal price for {country} (ENTSO-E 17.1.F, scheduled activation).
  ENTSO-E publishes the **same value for up and down**, and it does **not** publish the activated mFRR volumes
  for Spain or Portugal. The direction is therefore read indirectly:
  an mFRR price **above day-ahead** means the system was buying upward energy (**upward signal**),
  **below day-ahead** means it was buying downward energy (**downward signal**).
- **Offered up/down** are the mFRR energy bids submitted by balancing service providers (ENTSO-E 12.3.E).
- {country} joined MARI on **{mari_start:%B %Y}**; there is no mFRR price before that date.
"""
        )

    if pd.Timestamp(start) < mari_start:
        st.caption(f"ℹ️ mFRR prices for {country} start on {mari_start:%Y-%m-%d} (MARI go-live).")

    with st.spinner(f"Loading {country} mFRR data..."):
        df = load_mfrr_data(start, end, country)

    if df is None or df.empty:
        st.warning("No mFRR data available for the selected period.")
        return

    _render_kpis(df)
    if df["da_price"].isna().all():
        st.caption("Day-ahead prices are not in the local store for this period, so the spread is not available.")

    st.divider()
    aggregation = st.selectbox("Aggregation", list(_AGG_RULES), index=0, key="mfrr_agg")

    _chart_title(f"mFRR vs Day-Ahead Price ({country}, {aggregation})", _HELP_PRICE_SPREAD)
    st.plotly_chart(_price_spread_figure(df, aggregation, country), use_container_width=True)
    _source_caption(df)

    st.divider()
    st.markdown("### 🗓️ When does the system call up or down?")
    metric = st.radio(
        "Metric",
        ["Average spread (€/MWh)", "Upward signal (% of QHs)", "Average mFRR price (€/MWh)"],
        horizontal=True, key="mfrr_heatmap_metric",
    )
    heat = _heatmap_figure(df, metric)
    if heat is not None:
        _chart_title(f"{metric} by hour of day", _HELP_HEATMAP[metric])
        st.plotly_chart(heat, use_container_width=True)
        _source_caption(df)

    hist, n_clipped = _spread_histogram_figure(df)
    if hist is not None:
        _chart_title("Distribution of the mFRR − DA spread", _HELP_HISTOGRAM)
        st.plotly_chart(hist, use_container_width=True)
        if n_clipped:
            st.caption(f"{n_clipped} quarter-hours outside the 1st–99th percentile are grouped into the edge bins.")

    st.divider()
    st.markdown("### 📦 Offered mFRR energy (bid depth)")
    ts_fig, prof_fig = _offered_figures(df, aggregation)
    c1, c2 = st.columns(2)
    with c1:
        _chart_title(f"Offered mFRR energy ({aggregation})", _HELP_OFFERED_TS)
        st.plotly_chart(ts_fig, use_container_width=True)
    with c2:
        _chart_title("Average offered mFRR by hour of day", _HELP_OFFERED_PROFILE)
        st.plotly_chart(prof_fig, use_container_width=True)
    _source_caption(df)

    st.divider()
    st.download_button(
        "⬇️ Download mFRR data (CSV, 15 min)",
        data=df.to_csv(index_label="datetime").encode("utf-8"),
        file_name=f"mfrr_{country}_{start}_{end}.csv",
        mime="text/csv",
        key="mfrr_csv",
    )

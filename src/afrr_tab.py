"""aFRR balancing market tab (energy prices, activation, capacity band)."""

import logging

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

import afrr_store
import price_store
from data_loader import _get_entsoe_key, _sanitize

logger = logging.getLogger(__name__)

UP_COLOR = "#2ca02c"
DOWN_COLOR = "#d62728"
DA_COLOR = "#1f77b4"
TOTAL_COLOR = "#9467bd"

_AGG_RULES = {"15 min": None, "hourly": "1h", "daily": "D", "monthly": "MS"}
_QH_HOURS = 0.25

_COLUMNS = [
    "price_up", "price_down", "da_price",
    "offered_up", "offered_down", "activated_up", "activated_down",
    "band_up", "band_down", "band_price_up", "band_price_down",
]


# --------------------------------------------------------------------------- #
# Data
# --------------------------------------------------------------------------- #

@st.cache_data(show_spinner=False)
def load_afrr_data(start_date, end_date, country):
    """15-min frame (tz-naive local index) with aFRR energy prices, day-ahead
    price, offered/activated energy and capacity band for one zone. None when
    nothing is available.

    Days held in ``data/afrr/`` are read locally; days newer than the store
    are fetched from ENTSO-E (not saved).
    """
    zone = price_store.COUNTRY_ZONE.get(country, "ES")
    start = max(pd.Timestamp(start_date).normalize(), afrr_store.STORE_START)
    end = pd.Timestamp(end_date).normalize()
    today = pd.Timestamp.now(tz=afrr_store.LOCAL_TZ).tz_localize(None).normalize()
    end = min(end, today)
    if start > end:
        return None

    parts, sources = [], []
    cov = afrr_store.coverage_end()
    if cov is not None and start <= cov:
        df = afrr_store.read_range(start, min(end, cov))
        if not df.empty:
            parts.append(df)
            sources.append("Local store (ENTSO-E)")

    first_missing = cov + pd.Timedelta(days=1) if cov is not None else start
    if end >= first_missing:
        key = _get_entsoe_key()
        if key:
            try:
                df = afrr_store.fetch_entsoe(key, max(start, first_missing), end, zones=(zone,))
                if not df.empty:
                    parts.append(df)
                    sources.append("ENTSO-E API")
            except Exception as e:  # keep whatever the store gave
                logger.warning("aFRR live fetch failed: %s", _sanitize(e))

    if not parts:
        return None
    raw = pd.concat(parts).sort_index()
    raw = raw[~raw.index.duplicated(keep="last")]
    df = pd.DataFrame({
        f: raw[f"{zone}_{f}"]
        for f in afrr_store.FIELDS
    })
    # 0 MW offered in both directions is a not-yet-published placeholder (or
    # a publication gap): the activated values of those ISPs mean nothing.
    placeholder = (df["offered_up"] == 0) & (df["offered_down"] == 0)
    df.loc[placeholder, ["offered_up", "offered_down", "activated_up", "activated_down"]] = np.nan
    df = df.dropna(how="all")
    if df.empty:
        return None

    # Day-ahead price on the same 15-min grid (hourly before Oct 2025: the
    # hourly price applies to its four quarter-hours).
    da = price_store.read_range(start, end)
    if not da.empty and zone in da:
        df["da_price"] = da[zone].dropna().sort_index().reindex(
            df.index, method="ffill", tolerance=pd.Timedelta(minutes=59)
        )
    else:
        df["da_price"] = np.nan

    df.index = df.index.tz_convert(afrr_store.LOCAL_TZ).tz_localize(None)
    df.index.name = "datetime"
    df = df[_COLUMNS]
    df.attrs["source"] = " + ".join(sources)
    return df


def _aggregate(df, aggregation):
    rule = _AGG_RULES[aggregation]
    return df if rule is None else df.resample(rule).mean().dropna(how="all")


def _fmt(v, unit, decimals=1):
    return "n/a" if pd.isna(v) else f"{v:,.{decimals}f}{unit}"


# --------------------------------------------------------------------------- #
# Help texts (the (?) next to each chart title)
# --------------------------------------------------------------------------- #

_HELP_PRICES = (
    "**Top:** aFRR energy price for **upward** (green) and **downward** (red) activation, with the "
    "day-ahead price (blue), averaged at the chosen aggregation.\n\n"
    "- **Upward price:** paid to the providers that **increase** generation (or reduce consumption) "
    "when the system is short.\n"
    "- **Downward price:** paid **by** the providers that **reduce** generation when the system is long "
    "(they save fuel and buy the energy back at this price).\n"
    "- Up above day-ahead and down below it is the normal pattern; the gaps are the premium for "
    "flexibility.\n\n"
    "**Bottom:** average activated aFRR energy, upward above zero and downward below zero. "
    "The larger area shows which way the system was being balanced. A price with no activation "
    "behind it carries little weight."
)

_HELP_HEATMAP = {
    "Net activation (MW, up − down)": (
        "Average **activated up minus activated down** (MW) for each hour of the day (local time) "
        "and month (or day, for periods under two months).\n\n"
        "- **Green:** the system was mostly short at that hour and aFRR pushed **up**.\n"
        "- **Red:** mostly long, aFRR pushed **down** (typical with midday solar surplus).\n\n"
        "Repeating bands across months are structural patterns, such as the ramps around sunrise "
        "and sunset."
    ),
    "Upward energy price (€/MWh)": (
        "Average **upward** aFRR energy price for each hour of the day (local time) and month.\n\n"
        "Bright cells are the hours where upward activation paid most. Compare with the net "
        "activation view: high prices with little upward activation earn little."
    ),
    "Downward energy price (€/MWh)": (
        "Average **downward** aFRR energy price for each hour of the day (local time) and month.\n\n"
        "A provider activated downward pays this price for the energy it no longer produces, so "
        "**dark (low or negative) cells are the best hours** to be activated downward."
    ),
    "Band price up (€/MW/h)": (
        "Average price of the **upward capacity band** for each hour of the day (local time) and "
        "month, i.e. what 1 MW of upward reserve earned per hour just for being available.\n\n"
        "Bright cells are the hours where the system was short of upward reserve."
    ),
    "Band price down (€/MW/h)": (
        "Average price of the **downward capacity band** for each hour of the day (local time) and "
        "month, i.e. what 1 MW of downward reserve earned per hour just for being available."
    ),
}

_HELP_ACTIVATION = (
    "Average **activated aFRR energy** in each direction (MW over the period; MW × 0.25 h = MWh "
    "per quarter-hour).\n\n"
    "aFRR is activated automatically every few seconds to correct the area control error, so both "
    "directions are usually activated within the same quarter-hour. The balance between the two "
    "lines shows whether the system was mostly short (up) or long (down).\n\n"
    "Source: ENTSO-E 12.3.E, activated quantity of the aFRR energy bids."
)

_HELP_UTILISATION = (
    "**Activated ÷ offered** aFRR energy, per direction and **hour of the day** (local time), over "
    "the whole selected period.\n\n"
    "It shows how much of the offered flexibility is actually used: a higher share means a provider "
    "in that direction and hour is more likely to be activated and to earn the energy price on top "
    "of the band."
)

_HELP_BAND_PRICE = (
    "Price of the **aFRR capacity band**, €/MW per hour, per direction: what the TSO pays a provider "
    "for keeping 1 MW of reserve available, whether it is activated or not.\n\n"
    "This is usually the main revenue of an aFRR provider in Iberia. Until mid-2025 a single "
    "symmetric price was published for both directions, so the two lines overlap."
)

_HELP_BAND_PROFILE = (
    "Average band price for each **hour of the day** (local time) over the selected period.\n\n"
    "Shows when reserve availability is worth most. Hours where the up and down prices diverge are "
    "hours where the system is structurally short of one direction."
)

_HELP_BAND_REVENUE = (
    "**Cumulative band revenue of 1 MW** made available in the band in every quarter-hour of the "
    "period: Σ band price × 0.25 h.\n\n"
    "It covers only capacity payments: energy payments when activated (and the cost of being "
    "available) come on top. A steep slope marks periods with expensive reserve."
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
# Views
# --------------------------------------------------------------------------- #

def _render_kpis(df):
    up = df.dropna(subset=["price_up"])
    down = df.dropna(subset=["price_down"])
    up_da = up.dropna(subset=["da_price"])
    down_da = down.dropna(subset=["da_price"])
    act = df.dropna(subset=["activated_up", "activated_down"])
    net_up_share = (act["activated_up"] > act["activated_down"]).mean() * 100 if len(act) else np.nan
    util_rows = df.dropna(subset=["activated_up", "activated_down", "offered_up", "offered_down"])
    offered = util_rows["offered_up"].sum() + util_rows["offered_down"].sum()
    util = (util_rows["activated_up"].sum() + util_rows["activated_down"].sum()) / offered * 100 if offered else np.nan

    r1 = st.columns(4)
    r1[0].metric("Avg upward price", _fmt(up["price_up"].mean(), " €/MWh"),
                 help="Average aFRR upward energy price over the quarter-hours with a price (ENTSO-E 17.1.F).")
    r1[1].metric("Avg downward price", _fmt(down["price_down"].mean(), " €/MWh"),
                 help="Average aFRR downward energy price over the quarter-hours with a price (ENTSO-E 17.1.F).")
    r1[2].metric("Up premium vs DA", _fmt((up_da["price_up"] - up_da["da_price"]).mean(), " €/MWh"),
                 help="Average of upward price − day-ahead price: the extra paid for upward energy.")
    r1[3].metric("Down discount vs DA", _fmt((down_da["da_price"] - down_da["price_down"]).mean(), " €/MWh"),
                 help="Average of day-ahead price − downward price: what a provider saves per MWh "
                      "when it is activated downward instead of selling at day-ahead.")

    r2 = st.columns(4)
    r2[0].metric("Activated up", _fmt(act["activated_up"].sum() * _QH_HOURS / 1000, " GWh"),
                 help="Total upward aFRR energy activated over the period (ENTSO-E 12.3.E).")
    r2[1].metric("Activated down", _fmt(act["activated_down"].sum() * _QH_HOURS / 1000, " GWh"),
                 help="Total downward aFRR energy activated over the period (ENTSO-E 12.3.E).")
    r2[2].metric("Net upward QHs", _fmt(net_up_share, " %"),
                 help="Share of quarter-hours where more aFRR was activated up than down (system short).")
    r2[3].metric("Utilisation", _fmt(util, " %"),
                 help="Activated ÷ offered aFRR energy, both directions together.")

    r3 = st.columns(4)
    r3[0].metric("Avg band up", _fmt(df["band_up"].mean(), " MW", 0),
                 help="Average upward aFRR capacity contracted by the TSO (ENTSO-E 17.1.B).")
    r3[1].metric("Avg band down", _fmt(df["band_down"].mean(), " MW", 0),
                 help="Average downward aFRR capacity contracted by the TSO (ENTSO-E 17.1.B).")
    r3[2].metric("Avg band price up (€/MW/h)", _fmt(df["band_price_up"].mean(), "", 2),
                 help="Average price of the upward capacity band (ENTSO-E 17.1.C).")
    r3[3].metric("Avg band price down (€/MW/h)", _fmt(df["band_price_down"].mean(), "", 2),
                 help="Average price of the downward capacity band (ENTSO-E 17.1.C).")


def _area_trace(x, y, name, color):
    return go.Scatter(x=x, y=y, name=name, mode="lines", line=dict(color=color, width=1),
                      fill="tozeroy", fillcolor=color, opacity=0.6)


def _prices_figure(df, aggregation):
    agg = _aggregate(df[["price_up", "price_down", "da_price", "activated_up", "activated_down"]], aggregation)
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.06, row_heights=[0.65, 0.35])
    for col, name, color in (("price_up", "Upward price", UP_COLOR),
                             ("price_down", "Downward price", DOWN_COLOR),
                             ("da_price", "Day-ahead", DA_COLOR)):
        fig.add_trace(go.Scatter(x=agg.index, y=agg[col], name=name, mode="lines",
                                 line=dict(color=color, width=1.5)), row=1, col=1)
    fig.add_trace(_area_trace(agg.index, agg["activated_up"], "Activated up", UP_COLOR), row=2, col=1)
    fig.add_trace(_area_trace(agg.index, -agg["activated_down"], "Activated down", DOWN_COLOR), row=2, col=1)
    fig.update_traces(selector=dict(name="Activated down"),
                      customdata=agg["activated_down"],
                      hovertemplate="Activated down: %{customdata:.1f} MW<extra></extra>")
    fig.update_yaxes(title_text="€/MWh", row=1, col=1)
    fig.update_yaxes(title_text="Activated MW", row=2, col=1)
    fig.update_layout(hovermode="x unified", height=560, margin=dict(t=30),
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1))
    return fig


def _heatmap_figure(df, metric):
    column = {
        "Upward energy price (€/MWh)": "price_up",
        "Downward energy price (€/MWh)": "price_down",
        "Band price up (€/MW/h)": "band_price_up",
        "Band price down (€/MW/h)": "band_price_down",
    }.get(metric)
    data = df.copy()
    if column is None:
        data["value"] = data["activated_up"] - data["activated_down"]
        kwargs = dict(colorscale="RdYlGn", zmid=0, colorbar=dict(title="MW"))
    else:
        data["value"] = data[column]
        kwargs = dict(colorscale="Viridis", colorbar=dict(title="€/MW/h" if "band" in column else "€/MWh"))
    data = data.dropna(subset=["value"])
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
    grid = data.pivot_table(index="hour", columns="col", values="value", aggfunc="mean")
    fig = go.Figure(go.Heatmap(
        z=grid.values, x=grid.columns, y=grid.index, **kwargs,
        hovertemplate=f"{col_title} %{{x}}<br>Hour %{{y}}:00<br>%{{z:.1f}}<extra></extra>",
    ))
    fig.update_layout(xaxis_title=col_title, yaxis_title="Hour (local)",
                      yaxis=dict(autorange="reversed", dtick=2), height=500, margin=dict(t=30))
    return fig


def _activation_figures(df, aggregation):
    agg = _aggregate(df[["activated_up", "activated_down"]], aggregation)
    ts = go.Figure()
    ts.add_trace(go.Scatter(x=agg.index, y=agg["activated_up"], name="Activated up",
                            mode="lines", line=dict(color=UP_COLOR, width=1.5)))
    ts.add_trace(go.Scatter(x=agg.index, y=agg["activated_down"], name="Activated down",
                            mode="lines", line=dict(color=DOWN_COLOR, width=1.5)))
    ts.update_layout(yaxis_title="MW", hovermode="x unified", height=400, margin=dict(t=30),
                     legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1))

    rows = df.dropna(subset=["activated_up", "activated_down", "offered_up", "offered_down"])
    hourly = rows.groupby(rows.index.hour)[["activated_up", "activated_down", "offered_up", "offered_down"]].sum()
    util_up = hourly["activated_up"] / hourly["offered_up"].replace(0, np.nan) * 100
    util_down = hourly["activated_down"] / hourly["offered_down"].replace(0, np.nan) * 100
    hp = go.Figure()
    hp.add_trace(go.Scatter(x=util_up.index, y=util_up, name="Up", mode="lines+markers",
                            line=dict(color=UP_COLOR)))
    hp.add_trace(go.Scatter(x=util_down.index, y=util_down, name="Down", mode="lines+markers",
                            line=dict(color=DOWN_COLOR)))
    hp.update_layout(xaxis_title="Hour (local)", yaxis_title="% of offered", xaxis=dict(dtick=2),
                     hovermode="x unified", height=400, margin=dict(t=30),
                     legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1))
    hp.update_traces(hovertemplate="%{y:.1f} %")
    return ts, hp


def _band_figures(df, aggregation):
    agg = _aggregate(df[["band_price_up", "band_price_down"]], aggregation)
    ts = go.Figure()
    ts.add_trace(go.Scatter(x=agg.index, y=agg["band_price_up"], name="Band price up",
                            mode="lines", line=dict(color=UP_COLOR, width=1.5)))
    ts.add_trace(go.Scatter(x=agg.index, y=agg["band_price_down"], name="Band price down",
                            mode="lines", line=dict(color=DOWN_COLOR, width=1.5)))
    ts.update_layout(yaxis_title="€/MW/h", hovermode="x unified", height=400, margin=dict(t=30),
                     legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1))

    prof = df[["band_price_up", "band_price_down"]].groupby(df.index.hour).mean()
    hp = go.Figure()
    hp.add_trace(go.Scatter(x=prof.index, y=prof["band_price_up"], name="Up", mode="lines+markers",
                            line=dict(color=UP_COLOR)))
    hp.add_trace(go.Scatter(x=prof.index, y=prof["band_price_down"], name="Down", mode="lines+markers",
                            line=dict(color=DOWN_COLOR)))
    hp.update_layout(xaxis_title="Hour (local)", yaxis_title="€/MW/h", xaxis=dict(dtick=2),
                     hovermode="x unified", height=400, margin=dict(t=30),
                     legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1))
    return ts, hp


def _band_revenue(df):
    """Cumulative €/MW for 1 MW in the band (up, down, both), daily points."""
    rev = (df[["band_price_up", "band_price_down"]] * _QH_HOURS).fillna(0).resample("D").sum()
    rev = rev.loc[df[["band_price_up", "band_price_down"]].resample("D").count().sum(axis=1) > 0]
    cum = rev.cumsum()
    cum["both"] = cum["band_price_up"] + cum["band_price_down"]
    return cum


def _band_revenue_figure(cum):
    fig = go.Figure()
    for col, name, color in (("band_price_up", "1 MW up", UP_COLOR),
                             ("band_price_down", "1 MW down", DOWN_COLOR),
                             ("both", "1 MW up + 1 MW down", TOTAL_COLOR)):
        fig.add_trace(go.Scatter(x=cum.index, y=cum[col], name=name, mode="lines",
                                 line=dict(color=color, width=2)))
    fig.update_layout(yaxis_title="€ per MW", hovermode="x unified", height=400, margin=dict(t=30),
                      legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1))
    fig.update_traces(hovertemplate="%{y:,.0f} €")
    return fig


# --------------------------------------------------------------------------- #
# Tab
# --------------------------------------------------------------------------- #

def render_afrr_tab():
    st.subheader(
        "⚖️ aFRR Balancing Market",
        help="Automatic frequency restoration reserve (aFRR, 'secondary regulation'): capacity band "
             "contracted by the TSO plus the energy activated automatically to balance the system.",
    )

    if not st.session_state.get("data_submitted", False):
        st.info("Select a date range and country above and click 'Load Data'.")
        return

    start = st.session_state.submitted_start_date
    end = st.session_state.submitted_end_date
    country = st.session_state.submitted_country
    zone = price_store.COUNTRY_ZONE.get(country, "ES")

    with st.expander("ℹ️ How to read this tab"):
        st.markdown(
            f"""
- aFRR has two revenue streams. The **capacity band** pays providers (€/MW per hour) for keeping
  reserve available, upward and downward. **Activated energy** is then paid at the **upward price**
  or charged at the **downward price** (€/MWh) when the TSO's controller moves them.
- Unlike mFRR, ENTSO-E publishes **separate up and down prices** and the **activated volumes**, so
  the direction of balancing is read directly from the activation.
- Spain joined the European aFRR platform **PICASSO** on 17 June 2025; the price shown since then is
  the local 15-min aFRR price published by REE.
- Data for {country}: ENTSO-E 17.1.F (prices), 12.3.E (offered/activated), 17.1.B/C (band).
"""
        )

    gap_start, gap_end = afrr_store.PT_PRICE_GAP
    if zone == "PT" and pd.Timestamp(start) <= gap_end and pd.Timestamp(end) >= gap_start:
        st.caption(
            f"ℹ️ ENTSO-E has no aFRR energy prices for Portugal from {gap_start:%Y-%m-%d} to "
            f"{gap_end:%Y-%m-%d}: the price charts are empty there; activation and band data are complete."
        )

    with st.spinner(f"Loading {country} aFRR data..."):
        df = load_afrr_data(start, end, country)

    if df is None or df.empty:
        st.warning("No aFRR data available for the selected period.")
        return

    _render_kpis(df)

    st.divider()
    aggregation = st.selectbox("Aggregation", list(_AGG_RULES), index=0, key="afrr_agg")

    st.markdown("### 💶 Energy prices and activation")
    _chart_title(f"aFRR energy prices vs day-ahead ({country}, {aggregation})", _HELP_PRICES)
    st.plotly_chart(_prices_figure(df, aggregation), use_container_width=True)
    _source_caption(df)

    st.divider()
    st.markdown("### 🗓️ When is aFRR used and paid?")
    metric = st.radio("Metric", list(_HELP_HEATMAP), horizontal=True, key="afrr_heatmap_metric")
    heat = _heatmap_figure(df, metric)
    if heat is not None:
        _chart_title(f"{metric} by hour of day", _HELP_HEATMAP[metric])
        st.plotly_chart(heat, use_container_width=True)
        _source_caption(df)
    else:
        st.caption("No data for this metric in the selected period.")

    st.divider()
    st.markdown("### ⚡ Activated energy")
    act_fig, util_fig = _activation_figures(df, aggregation)
    c1, c2 = st.columns(2)
    with c1:
        _chart_title(f"Activated aFRR energy ({aggregation})", _HELP_ACTIVATION)
        st.plotly_chart(act_fig, use_container_width=True)
    with c2:
        _chart_title("Utilisation by hour of day", _HELP_UTILISATION)
        st.plotly_chart(util_fig, use_container_width=True)
    _source_caption(df)

    st.divider()
    st.markdown("### 🔋 Capacity band")
    cum = _band_revenue(df)
    if not cum.empty:
        b = st.columns(3)
        b[0].metric("1 MW up", _fmt(cum["band_price_up"].iloc[-1], " €", 0),
                    help="Band revenue of 1 MW of upward reserve available all period.")
        b[1].metric("1 MW down", _fmt(cum["band_price_down"].iloc[-1], " €", 0),
                    help="Band revenue of 1 MW of downward reserve available all period.")
        b[2].metric("1 MW up + 1 MW down", _fmt(cum["both"].iloc[-1], " €", 0),
                    help="Band revenue of 1 MW in each direction available all period.")
    band_ts, band_prof = _band_figures(df, aggregation)
    c1, c2 = st.columns(2)
    with c1:
        _chart_title(f"Band price ({aggregation})", _HELP_BAND_PRICE)
        st.plotly_chart(band_ts, use_container_width=True)
    with c2:
        _chart_title("Average band price by hour of day", _HELP_BAND_PROFILE)
        st.plotly_chart(band_prof, use_container_width=True)
    if not cum.empty:
        _chart_title("Cumulative band revenue of 1 MW", _HELP_BAND_REVENUE)
        st.plotly_chart(_band_revenue_figure(cum), use_container_width=True)
    _source_caption(df)

    st.divider()
    st.download_button(
        "⬇️ Download aFRR data (CSV, 15 min)",
        data=df.to_csv(index_label="datetime").encode("utf-8"),
        file_name=f"afrr_{country}_{start}_{end}.csv",
        mime="text/csv",
        key="afrr_csv",
    )

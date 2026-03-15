import streamlit as st
import yfinance as yf
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from datetime import datetime, timezone
import requests

sectors = st.session_state.sectors
FRED_API_KEY = st.secrets.get("FRED_API_KEY", "")

TRADING_DAYS_1W = 5
TRADING_DAYS_1M = 21


# ── Data fetching ────────────────────────────────────────────────────────────

@st.cache_data(ttl=600)
def get_fred_series(series_id, period_years=2):
    """Fetch a time series from FRED."""
    if not FRED_API_KEY:
        return None
    end = datetime.now()
    start = end.replace(year=end.year - period_years)
    url = "https://api.stlouisfed.org/fred/series/observations"
    params = {
        "series_id": series_id,
        "api_key": FRED_API_KEY,
        "file_type": "json",
        "observation_start": start.strftime("%Y-%m-%d"),
        "observation_end": end.strftime("%Y-%m-%d"),
    }
    try:
        resp = requests.get(url, params=params, timeout=15)
        data = resp.json()
        observations = data.get("observations", [])
        if not observations:
            return None
        records = []
        for obs in observations:
            if obs["value"] != ".":
                records.append({
                    "date": pd.to_datetime(obs["date"]),
                    "value": float(obs["value"]),
                })
        df = pd.DataFrame(records).set_index("date")
        return df["value"]
    except Exception:
        return None


@st.cache_data(ttl=600)
def get_yf_series(ticker, period="2y"):
    """Fetch price history from yfinance."""
    try:
        hist = yf.Ticker(ticker).history(period=period)
        if hist.empty:
            return None
        return hist["Close"]
    except Exception:
        return None


@st.cache_data(ttl=600)
def get_sector_avg(sector_tickers, period="2y"):
    """Equal-weighted normalised sector average."""
    all_series = []
    for name, ticker in sector_tickers.items():
        try:
            hist = yf.Ticker(ticker).history(period=period)
            if not hist.empty:
                close = hist["Close"]
                normalised = ((close / close.iloc[0]) - 1) * 100
                all_series.append(normalised)
        except Exception:
            continue
    if not all_series:
        return None
    combined = pd.concat(all_series, axis=1).ffill()
    return combined.mean(axis=1)


# ── Page header ──────────────────────────────────────────────────────────────

title_col, refresh_col = st.columns([4, 1])
title_col.title("📈 Freight & Commodities")
if refresh_col.button("🔄 Refresh", use_container_width=True):
    st.cache_data.clear()
    st.rerun()

st.caption(f"Data as of {datetime.now(timezone.utc).strftime('%d %b %Y, %H:%M UTC')}")

# ── Period selector ──────────────────────────────────────────────────────────

periods = {"3M": "3mo", "6M": "6mo", "1Y": "1y", "2Y": "2y"}
selected_period_label = st.pills(
    "Time period",
    list(periods.keys()),
    default="1Y",
    label_visibility="collapsed",
)
period = periods[selected_period_label] if selected_period_label else "1y"

# Map yf periods to FRED year counts
period_to_years = {"3mo": 0.25, "6mo": 0.5, "1y": 1, "2y": 2}
fred_years = period_to_years.get(period, 1)

# ── Fetch data ───────────────────────────────────────────────────────────────

with st.spinner("Fetching market data..."):
    brent = get_fred_series("DCOILBRENTEU", period_years=max(1, int(fred_years + 0.5)))
    bdry = get_yf_series("BDRY", period=period)
    dry_bulk_avg = get_sector_avg(sectors.get("Dry Bulk", {}), period=period)
    tanker_avg = get_sector_avg(sectors.get("Tankers", {}), period=period)

# ── Dry Bulk: BDRY vs Sector ─────────────────────────────────────────────────

st.subheader("Dry Bulk Freight")
st.caption("BDRY ETF (Breakwave Dry Bulk Shipping) tracks dry bulk freight futures — a proxy for the Baltic Dry Index")

if bdry is not None:
    fig_dry = make_subplots(specs=[[{"secondary_y": True}]])

    fig_dry.add_trace(
        go.Scatter(
            x=bdry.index, y=bdry,
            name="BDRY ETF",
            mode="lines",
            line=dict(color="#1f77b4"),
            hovertemplate="%{x|%b %d, %Y}<br>BDRY: $%{y:.2f}<extra></extra>",
        ),
        secondary_y=False,
    )

    if dry_bulk_avg is not None:
        fig_dry.add_trace(
            go.Scatter(
                x=dry_bulk_avg.index, y=dry_bulk_avg.round(2),
                name="Dry Bulk Sector Avg",
                mode="lines",
                line=dict(color="#ff7f0e", dash="dot"),
                hovertemplate="%{x|%b %d, %Y}<br>Sector: %{y:+.2f}%<extra></extra>",
            ),
            secondary_y=True,
        )

    fig_dry.update_layout(
        hovermode="x unified",
        margin=dict(l=0, r=0, t=10, b=0),
        legend=dict(orientation="h", yanchor="bottom", y=1.02),
    )
    fig_dry.update_yaxes(title_text="BDRY Price ($)", secondary_y=False)
    fig_dry.update_yaxes(title_text="Sector Avg Change (%)", secondary_y=True)
    st.plotly_chart(fig_dry, width="stretch")

    # Key metrics
    if len(bdry) >= TRADING_DAYS_1W:
        bdry_7d = ((bdry.iloc[-1] / bdry.iloc[-TRADING_DAYS_1W]) - 1) * 100
        bdry_30d = ((bdry.iloc[-1] / bdry.iloc[-TRADING_DAYS_1M]) - 1) * 100 if len(bdry) >= TRADING_DAYS_1M else None
        mc1, mc2, mc3 = st.columns(3)
        mc1.metric("BDRY Price", f"${bdry.iloc[-1]:.2f}")
        mc2.metric("7d Change", f"{bdry_7d:+.1f}%")
        mc3.metric("30d Change", f"{bdry_30d:+.1f}%" if bdry_30d is not None else "N/A")
else:
    st.warning("Unable to fetch BDRY data.")

# ── Tankers: Brent vs Sector ─────────────────────────────────────────────────

st.divider()
st.subheader("Tanker Market")
st.caption("Brent Crude Oil — a key driver of tanker demand and freight rates")

if brent is not None:
    # Trim brent to match the selected period
    cutoff = pd.Timestamp.now() - pd.DateOffset(years=fred_years)
    brent_trimmed = brent[brent.index >= cutoff]

    fig_tanker = make_subplots(specs=[[{"secondary_y": True}]])

    fig_tanker.add_trace(
        go.Scatter(
            x=brent_trimmed.index, y=brent_trimmed,
            name="Brent Crude ($/bbl)",
            mode="lines",
            line=dict(color="#2ca02c"),
            hovertemplate="%{x|%b %d, %Y}<br>Brent: $%{y:.2f}/bbl<extra></extra>",
        ),
        secondary_y=False,
    )

    if tanker_avg is not None:
        fig_tanker.add_trace(
            go.Scatter(
                x=tanker_avg.index, y=tanker_avg.round(2),
                name="Tanker Sector Avg",
                mode="lines",
                line=dict(color="#d62728", dash="dot"),
                hovertemplate="%{x|%b %d, %Y}<br>Sector: %{y:+.2f}%<extra></extra>",
            ),
            secondary_y=True,
        )

    fig_tanker.update_layout(
        hovermode="x unified",
        margin=dict(l=0, r=0, t=10, b=0),
        legend=dict(orientation="h", yanchor="bottom", y=1.02),
    )
    fig_tanker.update_yaxes(title_text="Brent Crude ($/bbl)", secondary_y=False)
    fig_tanker.update_yaxes(title_text="Sector Avg Change (%)", secondary_y=True)
    st.plotly_chart(fig_tanker, width="stretch")

    # Key metrics
    if len(brent_trimmed) >= TRADING_DAYS_1W:
        brent_7d = ((brent_trimmed.iloc[-1] / brent_trimmed.iloc[-TRADING_DAYS_1W]) - 1) * 100
        brent_30d = ((brent_trimmed.iloc[-1] / brent_trimmed.iloc[-TRADING_DAYS_1M]) - 1) * 100 if len(brent_trimmed) >= TRADING_DAYS_1M else None
        mc1, mc2, mc3 = st.columns(3)
        mc1.metric("Brent Crude", f"${brent_trimmed.iloc[-1]:.2f}/bbl")
        mc2.metric("7d Change", f"{brent_7d:+.1f}%")
        mc3.metric("30d Change", f"{brent_30d:+.1f}%" if brent_30d is not None else "N/A")
else:
    st.warning("Unable to fetch Brent Crude data from FRED. Check your API key.")

# ── Correlation summary ──────────────────────────────────────────────────────

st.divider()
st.subheader("Correlation")
st.caption("Rolling 30-day correlation between freight indicators and sector performance")

corr_cols = st.columns(2)

with corr_cols[0]:
    if bdry is not None and dry_bulk_avg is not None:
        # Align the two series on common dates
        combined = pd.DataFrame({"BDRY": bdry, "Sector": dry_bulk_avg}).dropna()
        if len(combined) >= TRADING_DAYS_1M:
            rolling_corr = combined["BDRY"].rolling(TRADING_DAYS_1M).corr(combined["Sector"])
            current_corr = rolling_corr.iloc[-1]

            fig_corr_dry = go.Figure()
            fig_corr_dry.add_trace(go.Scatter(
                x=rolling_corr.index, y=rolling_corr.round(3),
                name="BDRY vs Dry Bulk",
                mode="lines",
                line=dict(color="#1f77b4"),
                hovertemplate="%{x|%b %d, %Y}<br>Correlation: %{y:.3f}<extra></extra>",
            ))
            fig_corr_dry.add_hline(y=0, line_dash="dash", line_color="gray")
            fig_corr_dry.update_layout(
                title="BDRY vs Dry Bulk Sector",
                margin=dict(l=0, r=0, t=30, b=0),
                yaxis=dict(range=[-1, 1]),
            )
            st.plotly_chart(fig_corr_dry, width="stretch")
            st.metric("Current 30d Correlation", f"{current_corr:.3f}")
        else:
            st.info("Not enough data for correlation.")
    else:
        st.info("Missing data for dry bulk correlation.")

with corr_cols[1]:
    if brent is not None and tanker_avg is not None:
        cutoff = pd.Timestamp.now() - pd.DateOffset(years=fred_years)
        brent_trimmed = brent[brent.index >= cutoff]
        # Normalize timezones: FRED is tz-naive, yfinance is tz-aware
        tanker_avg_naive = tanker_avg.copy()
        tanker_avg_naive.index = tanker_avg_naive.index.tz_localize(None)
        combined = pd.DataFrame({"Brent": brent_trimmed, "Sector": tanker_avg_naive}).dropna()
        if len(combined) >= TRADING_DAYS_1M:
            rolling_corr = combined["Brent"].rolling(TRADING_DAYS_1M).corr(combined["Sector"])
            current_corr = rolling_corr.iloc[-1]

            fig_corr_tanker = go.Figure()
            fig_corr_tanker.add_trace(go.Scatter(
                x=rolling_corr.index, y=rolling_corr.round(3),
                name="Brent vs Tankers",
                mode="lines",
                line=dict(color="#2ca02c"),
                hovertemplate="%{x|%b %d, %Y}<br>Correlation: %{y:.3f}<extra></extra>",
            ))
            fig_corr_tanker.add_hline(y=0, line_dash="dash", line_color="gray")
            fig_corr_tanker.update_layout(
                title="Brent vs Tanker Sector",
                margin=dict(l=0, r=0, t=30, b=0),
                yaxis=dict(range=[-1, 1]),
            )
            st.plotly_chart(fig_corr_tanker, width="stretch")
            st.metric("Current 30d Correlation", f"{current_corr:.3f}")
        else:
            st.info("Not enough data for correlation.")
    else:
        st.info("Missing data for tanker correlation.")

import streamlit as st
import streamlit.components.v1 as components
import yfinance as yf
import pandas as pd
import plotly.graph_objects as go
import requests
from datetime import datetime, date, timezone

sectors = st.session_state.sectors

# Flat lookup
all_tickers = {}
for companies in sectors.values():
    all_tickers.update(companies)

TRADING_DAYS_1W = 5


# ── Page header ──────────────────────────────────────────────────────────────

title_col, refresh_col = st.columns([4, 1])
title_col.title("🚢 Operations")
if refresh_col.button("🔄 Refresh", use_container_width=True):
    st.cache_data.clear()
    st.rerun()

st.caption(f"Data as of {datetime.now(timezone.utc).strftime('%d %b %Y, %H:%M UTC')}")


# ══════════════════════════════════════════════════════════════════════════════
# 1. EARNINGS CALENDAR
# ══════════════════════════════════════════════════════════════════════════════

st.subheader("📅 Upcoming Earnings")


@st.cache_data(ttl=3600)
def get_earnings_calendar():
    """Fetch next earnings date for all tracked companies."""
    earnings = []
    for name, ticker in all_tickers.items():
        try:
            stock = yf.Ticker(ticker)
            cal = stock.calendar
            if cal is not None and not cal.empty if hasattr(cal, 'empty') else cal is not None:
                # calendar can be a dict or DataFrame depending on yfinance version
                if isinstance(cal, dict):
                    earn_date = cal.get("Earnings Date")
                    if isinstance(earn_date, list) and earn_date:
                        earn_date = earn_date[0]
                elif isinstance(cal, pd.DataFrame):
                    if "Earnings Date" in cal.columns:
                        earn_date = cal["Earnings Date"].iloc[0]
                    elif "Earnings Date" in cal.index:
                        earn_date = cal.loc["Earnings Date"].iloc[0]
                    else:
                        continue
                else:
                    continue

                if earn_date is not None:
                    # Some tickers return a list of dates — take the first
                    if isinstance(earn_date, list):
                        earn_date = earn_date[0] if earn_date else None
                    if earn_date is None:
                        continue

                    # Find which sector this company belongs to
                    sector = "Unknown"
                    for s_name, s_companies in sectors.items():
                        if name in s_companies:
                            sector = s_name
                            break

                    # Normalise to datetime.date to avoid mixed-type comparisons
                    if isinstance(earn_date, pd.Timestamp):
                        earn_date = earn_date.date()
                    elif isinstance(earn_date, datetime):
                        earn_date = earn_date.date()

                    earnings.append({
                        "Company": name,
                        "Ticker": ticker,
                        "Sector": sector,
                        "Earnings Date": earn_date,
                    })
        except Exception:
            continue

    # Sort by date ascending (nearest first)
    earnings.sort(key=lambda e: e["Earnings Date"] if e["Earnings Date"] else date.max)
    return earnings


earnings = get_earnings_calendar()
if earnings:
    earnings_df = pd.DataFrame(earnings)
    # Format dates nicely
    earnings_df["Earnings Date"] = pd.to_datetime(earnings_df["Earnings Date"]).dt.strftime("%d %b %Y")
    st.dataframe(earnings_df.set_index("Company"), width="stretch")
else:
    st.info("No upcoming earnings dates available.")


# ══════════════════════════════════════════════════════════════════════════════
# 2. BUNKER FUEL PROXIES
# ══════════════════════════════════════════════════════════════════════════════

st.divider()
st.subheader("⛽ Fuel & Commodity Prices")
st.caption("Commodity futures as proxies for bunker fuel costs — a major component of vessel operating expenses")

FUEL_TICKERS = {
    "WTI Crude (VLSFO proxy)": "CL=F",
    "Heating Oil (MGO proxy)": "HO=F",
    "Natural Gas": "NG=F",
    "Brent Crude": "BZ=F",
}


@st.cache_data(ttl=600)
def get_fuel_data():
    """Fetch current prices and 7d change for fuel commodities."""
    rows = []
    for name, ticker in FUEL_TICKERS.items():
        try:
            hist = yf.Ticker(ticker).history(period="1mo")
            if hist.empty or len(hist) < TRADING_DAYS_1W:
                continue
            current = hist["Close"].iloc[-1]
            w1 = ((current / hist["Close"].iloc[-TRADING_DAYS_1W]) - 1) * 100
            rows.append({
                "Commodity": name,
                "Price": current,
                "7d %": round(w1, 1),
            })
        except Exception:
            continue
    return rows


fuel_data = get_fuel_data()
if fuel_data:
    fuel_cols = st.columns(len(fuel_data))
    for col, item in zip(fuel_cols, fuel_data):
        col.metric(
            item["Commodity"],
            f"${item['Price']:.2f}",
            f"{item['7d %']:+.1f}%",
        )

    # Fuel price chart
    fuel_period = st.pills(
        "Fuel period",
        ["1M", "3M", "6M", "1Y"],
        default="3M",
        label_visibility="collapsed",
        key="fuel_period",
    )
    yf_period = {"1M": "1mo", "3M": "3mo", "6M": "6mo", "1Y": "1y"}.get(fuel_period, "3mo")

    fig_fuel = go.Figure()
    for name, ticker in FUEL_TICKERS.items():
        try:
            hist = yf.Ticker(ticker).history(period=yf_period)
            if not hist.empty:
                normalised = ((hist["Close"] / hist["Close"].iloc[0]) - 1) * 100
                fig_fuel.add_trace(go.Scatter(
                    x=normalised.index,
                    y=normalised.round(2),
                    name=name,
                    mode="lines",
                    hovertemplate="%{x|%b %d, %Y}<br>" + name + ": %{y:+.2f}%<extra></extra>",
                ))
        except Exception:
            continue

    fig_fuel.update_layout(
        hovermode="x unified",
        yaxis_title="Change (%)",
        margin=dict(l=0, r=0, t=10, b=0),
        legend=dict(orientation="h", yanchor="bottom", y=1.02),
    )
    st.plotly_chart(fig_fuel, width="stretch")
else:
    st.warning("Unable to fetch fuel price data.")


# ══════════════════════════════════════════════════════════════════════════════
# 3. PORT ACTIVITY (IMF PortWatch embed)
# ══════════════════════════════════════════════════════════════════════════════

st.divider()
st.subheader("🏗️ Port Activity")
st.caption("IMF PortWatch — real-time port call and trade volume indicators for 2 000+ ports worldwide")

portwatch_embed = """
<iframe
    src="https://portwatch.imf.org/pages/port-monitor"
    width="100%"
    height="600"
    style="border: 1px solid #ddd; border-radius: 8px;"
    loading="lazy"
></iframe>
"""
components.html(portwatch_embed, height=620)

st.caption("Source: [IMF PortWatch](https://portwatch.imf.org) · Data updated weekly on Tuesdays at 9 AM ET")


# ══════════════════════════════════════════════════════════════════════════════
# 4. LIVE VESSEL MAP
# ══════════════════════════════════════════════════════════════════════════════

st.divider()
st.subheader("🗺️ Live Vessel Map")
st.caption("MarineTraffic live vessel positions")

map_regions = {
    "Global": {"lat": 20, "lon": 20, "zoom": 2},
    "Singapore Strait": {"lat": 1.2, "lon": 103.8, "zoom": 10},
    "Rotterdam / ARA": {"lat": 51.9, "lon": 4.0, "zoom": 9},
    "Shanghai": {"lat": 31.2, "lon": 121.5, "zoom": 10},
    "Suez Canal": {"lat": 30.5, "lon": 32.3, "zoom": 9},
    "Panama Canal": {"lat": 9.1, "lon": -79.7, "zoom": 10},
    "US Gulf Coast": {"lat": 28.5, "lon": -90.0, "zoom": 7},
    "Arabian Gulf": {"lat": 26.0, "lon": 52.0, "zoom": 7},
}

selected_region = st.pills(
    "Map region",
    list(map_regions.keys()),
    default="Global",
    label_visibility="collapsed",
    key="map_region",
)

region = map_regions.get(selected_region, map_regions["Global"])

# MarineTraffic embed
mt_embed = f"""
<script type="text/javascript">
    var width="100%";
    var height="500";
    var border="1";
    var shownames="true";
    var maptype="4";
    var latitude="{region['lat']}";
    var longitude="{region['lon']}";
    var zoom="{region['zoom']}";
    var trackvessel="0";
    var fleet="";
    var language="en";
    var showmenu="";
    var remember="false";
</script>
<script type="text/javascript" src="https://www.marinetraffic.com/js/embed.js"></script>
"""

components.html(mt_embed, height=520)

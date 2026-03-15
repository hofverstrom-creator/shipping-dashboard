import streamlit as st
import yfinance as yf
import pandas as pd
import plotly.graph_objects as go
import feedparser
import requests
from datetime import datetime, timezone
from time import mktime

FRED_API_KEY = st.secrets.get("FRED_API_KEY", "")

TRADING_DAYS_1W = 5
TRADING_DAYS_1M = 21

sectors = st.session_state.sectors

# Flat lookup
all_tickers = {}
for companies in sectors.values():
    all_tickers.update(companies)


@st.cache_data(ttl=300)
def get_sector_summary(sector_tickers):
    """Fetch key metrics for all tickers in a sector, return summary stats."""
    prices_7d = []
    prices_30d = []
    div_yields = []

    for name, ticker in sector_tickers.items():
        try:
            stock = yf.Ticker(ticker)
            hist = stock.history(period="6mo")
            if hist.empty:
                continue
            current = hist["Close"].iloc[-1]

            if len(hist) >= TRADING_DAYS_1W:
                w1 = ((current / hist["Close"].iloc[-TRADING_DAYS_1W]) - 1) * 100
                prices_7d.append(w1)
            if len(hist) >= TRADING_DAYS_1M:
                m1 = ((current / hist["Close"].iloc[-TRADING_DAYS_1M]) - 1) * 100
                prices_30d.append(m1)

            dividends = stock.dividends
            if not dividends.empty:
                twelve_months_ago = pd.Timestamp.now(tz=dividends.index.tz) - pd.DateOffset(months=12)
                ttm_dividends = dividends[dividends.index >= twelve_months_ago].sum()
                if ttm_dividends > 0 and current > 0:
                    div_yields.append((ttm_dividends / current) * 100)
        except Exception:
            continue

    return {
        "avg_7d": round(sum(prices_7d) / len(prices_7d), 1) if prices_7d else None,
        "avg_30d": round(sum(prices_30d) / len(prices_30d), 1) if prices_30d else None,
        "avg_div": round(sum(div_yields) / len(div_yields), 1) if div_yields else None,
        "count": len(sector_tickers),
    }


@st.cache_data(ttl=300)
def get_sector_performance_series(sector_tickers, period="6mo"):
    """Get equal-weighted normalised performance for a sector."""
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
title_col.title("🚢 Shipping Dashboard")
if refresh_col.button("🔄 Refresh", use_container_width=True):
    st.cache_data.clear()
    st.rerun()

st.caption(f"Data as of {datetime.now(timezone.utc).strftime('%d %b %Y, %H:%M UTC')}")

# ── Sector summary cards ─────────────────────────────────────────────────────

st.subheader("Sector Overview")

cols = st.columns(len(sectors))
for col, (sector_name, companies) in zip(cols, sectors.items()):
    summary = get_sector_summary(companies)
    with col:
        st.markdown(f"**{sector_name}**")
        st.caption(f"{summary['count']} companies")
        if summary["avg_7d"] is not None:
            st.metric("7d Avg", f"{summary['avg_7d']:+.1f}%")
        else:
            st.metric("7d Avg", "N/A")
        if summary["avg_30d"] is not None:
            st.metric("30d Avg", f"{summary['avg_30d']:+.1f}%")
        else:
            st.metric("30d Avg", "N/A")
        if summary["avg_div"] is not None:
            st.metric("TTM Div Yield", f"{summary['avg_div']:.1f}%")
        else:
            st.metric("TTM Div Yield", "N/A")

# ── Sector performance chart ─────────────────────────────────────────────────

st.divider()
st.subheader("Sector Performance")

periods = {"1M": "1mo", "3M": "3mo", "6M": "6mo", "YTD": "ytd", "1Y": "1y"}
selected_period_label = st.pills(
    "Time period",
    list(periods.keys()),
    default="6M",
    label_visibility="collapsed",
)
period = periods[selected_period_label] if selected_period_label else "6mo"

fig = go.Figure()
for sector_name, companies in sectors.items():
    series = get_sector_performance_series(companies, period)
    if series is not None:
        fig.add_trace(go.Scatter(
            x=series.index,
            y=series.round(2),
            name=sector_name,
            mode="lines",
            hovertemplate="%{x|%b %d, %Y}<br>" + sector_name + ": %{y:+.2f}%<extra></extra>",
        ))

fig.update_layout(
    hovermode="x unified",
    yaxis_title="Avg Change (%)",
    margin=dict(l=0, r=0, t=10, b=0),
    legend=dict(orientation="h", yanchor="bottom", y=1.02),
)
st.plotly_chart(fig, width="stretch")

# ── Top movers ───────────────────────────────────────────────────────────────

st.divider()
st.subheader("Top Movers (7d)")


@st.cache_data(ttl=300)
def get_all_movers():
    """Fetch 7d change for every stock across all sectors."""
    movers = []
    for sector_name, companies in sectors.items():
        for name, ticker in companies.items():
            try:
                stock = yf.Ticker(ticker)
                hist = stock.history(period="1mo")
                if hist.empty or len(hist) < TRADING_DAYS_1W:
                    continue
                current = hist["Close"].iloc[-1]
                w1 = ((current / hist["Close"].iloc[-TRADING_DAYS_1W]) - 1) * 100
                movers.append({
                    "Company": name,
                    "Sector": sector_name,
                    "7d %": round(w1, 1),
                })
            except Exception:
                continue
    return movers


movers = get_all_movers()
if movers:
    movers_df = pd.DataFrame(movers)

    gainers_col, losers_col = st.columns(2)

    with gainers_col:
        st.markdown("**Top Gainers**")
        top5 = movers_df.nlargest(5, "7d %").reset_index(drop=True)
        top5.index = top5.index + 1
        st.dataframe(
            top5.style.format({"7d %": "{:+.1f}%"}).map(
                lambda v: "color: green" if isinstance(v, (int, float)) and v > 0 else "",
                subset=["7d %"],
            ),
            width="stretch",
            hide_index=False,
        )

    with losers_col:
        st.markdown("**Top Losers**")
        bottom5 = movers_df.nsmallest(5, "7d %").reset_index(drop=True)
        bottom5.index = bottom5.index + 1
        st.dataframe(
            bottom5.style.format({"7d %": "{:+.1f}%"}).map(
                lambda v: "color: red" if isinstance(v, (int, float)) and v < 0 else "",
                subset=["7d %"],
            ),
            width="stretch",
            hide_index=False,
        )

# ── Latest Headlines ─────────────────────────────────────────────────────────

HEADLINE_FEEDS = {
    "gCaptain": "https://gcaptain.com/feed/",
    "Hellenic Shipping News": "https://www.hellenicshippingnews.com/feed/",
    "The Maritime Executive": "https://www.maritime-executive.com/articles.rss",
    "World Maritime News": "https://worldmaritimenews.com/feed/",
}


@st.cache_data(ttl=600)
def get_latest_headlines(max_items=5):
    """Fetch a handful of recent headlines for the overview."""
    articles = []
    for source_name, url in HEADLINE_FEEDS.items():
        try:
            feed = feedparser.parse(url)
            for entry in feed.entries[:10]:
                pub_date = None
                if hasattr(entry, "published_parsed") and entry.published_parsed:
                    pub_date = datetime.fromtimestamp(mktime(entry.published_parsed), tz=timezone.utc)
                elif hasattr(entry, "updated_parsed") and entry.updated_parsed:
                    pub_date = datetime.fromtimestamp(mktime(entry.updated_parsed), tz=timezone.utc)
                articles.append({
                    "title": entry.get("title", "No title"),
                    "link": entry.get("link", ""),
                    "source": source_name,
                    "date": pub_date,
                })
        except Exception:
            continue

    articles.sort(key=lambda a: a["date"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)

    # Deduplicate
    seen = set()
    unique = []
    for a in articles:
        t = a["title"].lower().strip()
        if t not in seen:
            seen.add(t)
            unique.append(a)

    return unique[:max_items]


st.divider()
headline_col, placeholder_col = st.columns(2)

with headline_col:
    st.subheader("📰 Latest Headlines")
    headlines = get_latest_headlines()
    if headlines:
        for article in headlines:
            date_str = article["date"].strftime("%d %b, %H:%M") if article["date"] else ""
            st.markdown(f"**[{article['title']}]({article['link']})**")
            st.caption(f"{article['source']}  ·  {date_str}")
    else:
        st.info("Unable to fetch headlines. Check your connection.")

with placeholder_col:
    st.subheader("📈 Freight Snapshot")

    @st.cache_data(ttl=600)
    def get_freight_snapshot():
        """Get current BDRY and Brent values for overview."""
        snapshot = {}
        # BDRY
        try:
            bdry = yf.Ticker("BDRY").history(period="1mo")
            if not bdry.empty and len(bdry) >= 5:
                current = bdry["Close"].iloc[-1]
                w1 = ((current / bdry["Close"].iloc[-5]) - 1) * 100
                snapshot["bdry_price"] = current
                snapshot["bdry_7d"] = w1
        except Exception:
            pass
        # Brent from FRED
        if FRED_API_KEY:
            try:
                url = "https://api.stlouisfed.org/fred/series/observations"
                params = {
                    "series_id": "DCOILBRENTEU",
                    "api_key": FRED_API_KEY,
                    "file_type": "json",
                    "sort_order": "desc",
                    "limit": 30,
                }
                resp = requests.get(url, params=params, timeout=10)
                obs = [o for o in resp.json().get("observations", []) if o["value"] != "."]
                if len(obs) >= 6:
                    current = float(obs[0]["value"])
                    week_ago = float(obs[5]["value"])
                    snapshot["brent_price"] = current
                    snapshot["brent_7d"] = ((current / week_ago) - 1) * 100
            except Exception:
                pass
        return snapshot

    snap = get_freight_snapshot()
    if snap.get("bdry_price"):
        st.metric("BDRY (Dry Bulk Freight)",
                  f"${snap['bdry_price']:.2f}",
                  f"{snap.get('bdry_7d', 0):+.1f}% 7d")
    if snap.get("brent_price"):
        st.metric("Brent Crude",
                  f"${snap['brent_price']:.2f}/bbl",
                  f"{snap.get('brent_7d', 0):+.1f}% 7d")

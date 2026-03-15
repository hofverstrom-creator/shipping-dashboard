import streamlit as st
import yfinance as yf
import pandas as pd
import plotly.graph_objects as go
from datetime import datetime, timezone

# Named constants for approximate trading-day counts
TRADING_DAYS_1W = 5
TRADING_DAYS_1M = 21

sectors = st.session_state.sectors

# Flat lookup for convenience (company name → ticker)
all_tickers = {}
for companies in sectors.values():
    all_tickers.update(companies)


# ── Data fetching ────────────────────────────────────────────────────────────

# Currency symbols by ISO code
CURRENCY_SYMBOLS = {
    "USD": "$",
    "DKK": "kr ",
    "EUR": "€",
    "CNY": "¥",
    "GBP": "£",
    "NOK": "kr ",
    "SEK": "kr ",
    "HKD": "HK$",
}


@st.cache_data(ttl=300)
def get_stock_data(ticker):
    stock = yf.Ticker(ticker)
    hist = stock.history(period="6mo")
    if hist.empty:
        return None
    current = hist["Close"].iloc[-1]
    w1 = ((current / hist["Close"].iloc[-TRADING_DAYS_1W]) - 1) * 100 if len(hist) >= TRADING_DAYS_1W else None
    m1 = ((current / hist["Close"].iloc[-TRADING_DAYS_1M]) - 1) * 100 if len(hist) >= TRADING_DAYS_1M else None
    m6 = ((current / hist["Close"].iloc[0]) - 1) * 100
    info = stock.info
    market_cap = info.get("marketCap", None)
    market_cap_raw = market_cap if market_cap else 0  # keep numeric for sorting
    pe_ratio = info.get("trailingPE", None)
    currency = info.get("currency", "USD")
    symbol = CURRENCY_SYMBOLS.get(currency, currency + " ")

    # 52-week range position
    wk52_high = info.get("fiftyTwoWeekHigh", None)
    wk52_low = info.get("fiftyTwoWeekLow", None)
    if wk52_high and wk52_low and wk52_high != wk52_low:
        wk52_pct = round(((current - wk52_low) / (wk52_high - wk52_low)) * 100, 0)
    else:
        wk52_pct = None

    # Format price: skip decimals for large-value currencies (DKK, NOK, SEK, etc.)
    if current >= 1000:
        price_str = f"{symbol}{current:,.0f}"
    else:
        price_str = f"{symbol}{current:.2f}"

    # Calculate trailing-12-month dividend yield from actual payments
    div_yield = None
    dividends = stock.dividends
    if not dividends.empty:
        twelve_months_ago = pd.Timestamp.now(tz=dividends.index.tz) - pd.DateOffset(months=12)
        ttm_dividends = dividends[dividends.index >= twelve_months_ago].sum()
        if ttm_dividends > 0 and current > 0:
            div_yield = round((ttm_dividends / current) * 100, 1)

    return {
        "Price": price_str,
        "7d %": round(w1, 1) if w1 is not None and not pd.isna(w1) else None,
        "30d %": round(m1, 1) if m1 is not None and not pd.isna(m1) else None,
        "180d %": round(m6, 1),
        "52w Range": wk52_pct,
        "TTM Div Yield": div_yield,
        "P/E": round(pe_ratio, 1) if pe_ratio else None,
        "Mkt Cap ($B)": round(market_cap_raw / 1e9, 1) if market_cap_raw else None,
    }


@st.cache_data(ttl=300)
def get_chart_history(ticker, period):
    """Cached fetch for chart price history."""
    hist = yf.Ticker(ticker).history(period=period)
    if hist.empty:
        return None
    return hist["Close"]


@st.cache_data(ttl=300)
def get_currency(ticker):
    """Cached currency lookup for a ticker."""
    info = yf.Ticker(ticker).info
    return info.get("currency", "USD")


# ── Header: title + refresh + timestamp ──────────────────────────────────────

title_col, refresh_col = st.columns([4, 1])
title_col.title("📊 Shipping Stocks")
if refresh_col.button("🔄 Refresh", use_container_width=True):
    st.cache_data.clear()
    st.rerun()

st.caption(f"Data as of {datetime.now(timezone.utc).strftime('%d %b %Y, %H:%M UTC')}")

# ── Stock Tables (one per sector) ────────────────────────────────────────────

pct_cols = ["7d %", "30d %", "180d %"]


def color_pct(val):
    """Return CSS color based on sign of a numeric value."""
    if pd.isna(val):
        return ""
    return "color: red" if val < 0 else "color: green"


def color_52w(val):
    """Color the 52-week range: green near high, red near low."""
    if pd.isna(val):
        return ""
    if val >= 70:
        return "color: green"
    elif val <= 30:
        return "color: red"
    return ""


with st.spinner("Fetching prices..."):
    for sector_name, companies in sectors.items():
        rows = []
        for name, ticker in companies.items():
            data = get_stock_data(ticker)
            if data:
                row = {"Company": name, "Ticker": ticker}
                row.update(data)
                rows.append(row)

        if rows:
            sector_df = pd.DataFrame(rows).set_index("Company")

            # Add news mention counts from session_state (populated by News page)
            mentions = st.session_state.get("news_mentions", {})
            sector_df["News"] = [mentions.get(name, 0) for name in sector_df.index]

            # Default sort by market cap descending
            sector_df = sector_df.sort_values("Mkt Cap ($B)", ascending=False, na_position="last")

            # ── Sector summary metrics ───────────────────────────────────
            avg_7d = sector_df["7d %"].mean()
            avg_30d = sector_df["30d %"].mean()
            avg_div = sector_df["TTM Div Yield"].mean()

            with st.expander(f"**{sector_name}**", expanded=True):
                m1, m2, m3 = st.columns(3)
                m1.metric("Avg 7d Change", f"{avg_7d:+.1f}%" if pd.notna(avg_7d) else "N/A")
                m2.metric("Avg 30d Change", f"{avg_30d:+.1f}%" if pd.notna(avg_30d) else "N/A")
                m3.metric("Avg TTM Div Yield", f"{avg_div:.1f}%" if pd.notna(avg_div) else "N/A")

                # ── Styled table ─────────────────────────────────────────
                format_dict = {col: "{:+.1f}%" for col in pct_cols}
                format_dict["52w Range"] = "{:.0f}%"
                format_dict["TTM Div Yield"] = "{:.1f}%"
                format_dict["P/E"] = "{:.1f}"
                format_dict["Mkt Cap ($B)"] = "${:.1f}B"
                format_dict["News"] = "{:.0f}"

                styled = (
                    sector_df.style
                    .format(format_dict, na_rep="N/A")
                    .map(color_pct, subset=pct_cols)
                    .map(color_52w, subset=["52w Range"])
                )
                st.dataframe(styled, width="stretch")

# ── Price Chart ──────────────────────────────────────────────────────────────

st.divider()
st.subheader("📈 Price Chart")

# Company picker grouped by sector
for sector_name, companies in sectors.items():
    st.caption(sector_name)
    # Use a unique key per sector to avoid widget key collisions
    selected = st.pills(
        sector_name,
        list(companies.keys()),
        selection_mode="multi",
        label_visibility="collapsed",
        key=f"pills_{sector_name}",
    )
    # Accumulate selections in session state
    if f"chart_selection_{sector_name}" not in st.session_state:
        st.session_state[f"chart_selection_{sector_name}"] = []
    st.session_state[f"chart_selection_{sector_name}"] = selected if selected else []

# Gather all selected companies across sectors
selected_companies = []
for sector_name in sectors:
    selected_companies.extend(st.session_state.get(f"chart_selection_{sector_name}", []))

periods = {"1D": "1d", "5D": "5d", "1M": "1mo", "3M": "3mo", "6M": "6mo", "YTD": "ytd", "1Y": "1y", "Max": "max"}

selected_period_label = st.pills(
    "Time period",
    list(periods.keys()),
    default="6M",
    label_visibility="collapsed",
)

period = periods[selected_period_label] if selected_period_label else "6mo"

if selected_companies:
    chart_data = pd.DataFrame()
    company_currencies = {}
    for company in selected_companies:
        ticker = all_tickers[company]
        series = get_chart_history(ticker, period)
        if series is not None:
            chart_data[company] = series
            currency = get_currency(ticker)
            company_currencies[company] = CURRENCY_SYMBOLS.get(currency, currency + " ")

    # Auto-force normalize when selected companies use different currencies
    unique_currencies = set(company_currencies.values())
    mixed_currencies = len(unique_currencies) > 1

    if mixed_currencies:
        normalize = st.toggle("Normalize to % change", value=True, disabled=True,
                              help="Normalization is required when comparing stocks in different currencies")
    else:
        normalize = st.toggle("Normalize to % change", value=len(selected_companies) > 1)

    if chart_data.empty:
        st.warning("No price data available for the selected companies and period.")
    else:
        if normalize:
            chart_data = (((chart_data / chart_data.iloc[0]) - 1) * 100).round(2)

        fig = go.Figure()
        for company in chart_data.columns:
            sym = company_currencies.get(company, "$")
            if normalize:
                hover = "%{x|%b %d, %Y}<br>" + company + ": %{y:+.2f}%<extra></extra>"
                yaxis_title = "Change (%)"
            else:
                hover = "%{x|%b %d, %Y}<br>" + company + ": " + sym + "%{y:,.2f}<extra></extra>"
                common_sym = next(iter(unique_currencies))
                yaxis_title = f"Price ({common_sym.strip()})"

            fig.add_trace(go.Scatter(
                x=chart_data.index,
                y=chart_data[company],
                name=company,
                mode="lines",
                hovertemplate=hover,
            ))

        fig.update_layout(
            hovermode="x unified",
            yaxis_title=yaxis_title,
            margin=dict(l=0, r=0, t=10, b=0),
            legend=dict(orientation="h", yanchor="bottom", y=1.02),
        )
        st.plotly_chart(fig, width="stretch")
else:
    st.info("Select companies above to show the chart.")

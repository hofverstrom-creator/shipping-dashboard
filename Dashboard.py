import streamlit as st

st.config.set_option("server.runOnSave", True)

st.set_page_config(page_title="Shipping Dashboard", layout="wide")

# ── Shared config: sectors & tickers (available to all pages via st.session_state) ──

if "sectors" not in st.session_state:
    st.session_state.sectors = {
        "Container Shipping": {
            "Maersk": "MAERSK-B.CO",
            "COSCO Shipping": "601919.SS",
            "Hapag-Lloyd": "HLAG.DE",
            "ZIM": "ZIM",
            "Matson": "MATX",
            "Costamare": "CMRE",
            "Global Ship Lease": "GSL",
            "Euroseas": "ESEA",
        },
        "Tankers": {
            "Frontline": "FRO",
            "DHT Holdings": "DHT",
            "Scorpio Tankers": "STNG",
            "Teekay Tankers": "TNK",
            "International Seaways": "INSW",
            "Dorian LPG": "LPG",
            "Flex LNG": "FLNG",
"Nordic American Tankers": "NAT",
            "Okeanis Eco Tankers": "ECO",
            "CMB.TECH": "CMBT",
            "TORM": "TRMD",
            "Tsakos Energy Navigation": "TEN",
            "Hafnia": "HAFN",
        },
        "Dry Bulk": {
            "Genco Shipping": "GNK",
            "Star Bulk": "SBLK",
            "Diana Shipping": "DSX",
            "Eagle Bulk": "EGLE",
            "Globus Maritime": "GLBS",
            "Safe Bulkers": "SB",
            "Seanergy Maritime": "SHIP",
        },
    }

# ── Navigation ───────────────────────────────────────────────────────────────

pages = {
    "": [
        st.Page("pages/overview.py", title="Overview", icon="🏠", default=True),
    ],
    "Market": [
        st.Page("pages/stocks.py", title="Stocks", icon="📊"),
    ],
    "Intelligence": [
        st.Page("pages/news.py", title="News", icon="📰"),
        st.Page("pages/freight.py", title="Freight & Commodities", icon="📈"),
    ],
    "Operations": [
        st.Page("pages/operations.py", title="Operations", icon="🚢"),
    ],
}

pg = st.navigation(pages)
pg.run()

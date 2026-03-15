import streamlit as st
import feedparser
import re
from datetime import datetime, timezone
from time import mktime

sectors = st.session_state.sectors

# Flat lookup: company name → ticker
all_tickers = {}
for companies in sectors.values():
    all_tickers.update(companies)

# Reverse lookup: sector name → list of company names
sector_companies = {sector: list(companies.keys()) for sector, companies in sectors.items()}

# Build word-boundary regex patterns for each company to avoid substring false positives
# e.g. "FRO" should not match "from", "NAT" should not match "natural"
COMPANY_PATTERNS = {}
for name, ticker in all_tickers.items():
    keywords = [re.escape(name.lower())]
    # Only include ticker if 4+ chars, or use word-boundary matching for short ones
    keywords.append(re.escape(ticker.lower()))
    # Add first word of company name if distinctive and long enough
    first_word = name.split()[0].lower()
    if first_word not in ("the", "a", "international") and len(first_word) >= 5:
        keywords.append(re.escape(first_word))
    # Compile a single pattern with word boundaries for all keywords
    combined = "|".join(rf"\b{kw}\b" for kw in keywords)
    COMPANY_PATTERNS[name] = re.compile(combined, re.IGNORECASE)


# ── Sentiment keywords ───────────────────────────────────────────────────────

POSITIVE_WORDS = {
    "surge", "surges", "surging", "rally", "rallies", "rallying", "record",
    "soar", "soars", "soaring", "boom", "booming", "jump", "jumps", "jumping",
    "gain", "gains", "profit", "profits", "profitable", "upgrade", "upgraded",
    "recover", "recovery", "rebound", "rebounds", "outperform", "bullish",
    "strong", "strengthen", "strengthens", "growth", "expand", "expansion",
    "dividend", "buyback", "award", "awarded", "order", "orders", "contract",
    "launch", "launches", "deal", "partnership", "milestone", "beat", "beats",
    "exceed", "exceeds", "high", "highs", "upside", "positive",
}

NEGATIVE_WORDS = {
    "slump", "slumps", "slumping", "crash", "crashes", "crashing", "decline",
    "declines", "declining", "drop", "drops", "dropping", "fall", "falls",
    "falling", "loss", "losses", "bankrupt", "bankruptcy", "default", "crisis",
    "downturn", "downgrade", "downgraded", "bearish", "weak", "weakens",
    "collapse", "collapses", "plunge", "plunges", "plunging", "risk", "risks",
    "warning", "warns", "layoff", "layoffs", "cut", "cuts", "slash", "slashes",
    "suspend", "suspends", "delay", "delays", "fine", "fined", "penalty",
    "sanctions", "seized", "grounding", "spill", "sinks", "sank", "wreck",
    "low", "lows", "miss", "misses", "below", "negative", "threat",
}


def get_sentiment(text):
    """Return 'positive', 'negative', or 'neutral' based on keyword matching."""
    words = set(re.findall(r"\b[a-z]+\b", text.lower()))
    pos_count = len(words & POSITIVE_WORDS)
    neg_count = len(words & NEGATIVE_WORDS)
    if pos_count > neg_count:
        return "positive"
    elif neg_count > pos_count:
        return "negative"
    return "neutral"


def sentiment_badge(sentiment):
    """Return a colored markdown badge for sentiment."""
    if sentiment == "positive":
        return ":green[▲ Positive]"
    elif sentiment == "negative":
        return ":red[▼ Negative]"
    return ""


# ── RSS feed sources ─────────────────────────────────────────────────────────

RSS_FEEDS = {
    "gCaptain": "https://gcaptain.com/feed/",
    "Hellenic Shipping News": "https://www.hellenicshippingnews.com/feed/",
    "The Maritime Executive": "https://www.maritime-executive.com/articles.rss",
    "Offshore Energy": "https://www.offshore-energy.biz/feed/",
    "Seatrade Maritime": "https://www.seatrade-maritime.com/rss.xml",
    "ShipInsight": "https://shipinsight.com/feed/",
    "Safety4Sea": "https://safety4sea.com/feed/",
    "World Maritime News": "https://worldmaritimenews.com/feed/",
}


def find_mentioned_tickers(text):
    """Return a list of tickers for companies mentioned in the text."""
    mentioned = []
    for name, pattern in COMPANY_PATTERNS.items():
        if pattern.search(text):
            mentioned.append(all_tickers[name])
    return mentioned


@st.cache_data(ttl=600)
def fetch_all_feeds():
    """Fetch and merge all RSS feeds. Returns (articles, feed_status)."""
    articles = []
    feed_status = {}  # source_name → {"ok": bool, "count": int}

    for source_name, url in RSS_FEEDS.items():
        try:
            feed = feedparser.parse(url)
            entry_count = 0
            for entry in feed.entries[:30]:
                pub_date = None
                if hasattr(entry, "published_parsed") and entry.published_parsed:
                    pub_date = datetime.fromtimestamp(mktime(entry.published_parsed), tz=timezone.utc)
                elif hasattr(entry, "updated_parsed") and entry.updated_parsed:
                    pub_date = datetime.fromtimestamp(mktime(entry.updated_parsed), tz=timezone.utc)

                summary = ""
                if hasattr(entry, "summary"):
                    summary = re.sub(r"<[^>]+>", "", entry.summary)
                    summary = summary[:300] + "..." if len(summary) > 300 else summary

                text_for_sentiment = entry.get("title", "") + " " + summary
                sentiment = get_sentiment(text_for_sentiment)
                mentioned = find_mentioned_tickers(text_for_sentiment)

                articles.append({
                    "title": entry.get("title", "No title"),
                    "link": entry.get("link", ""),
                    "source": source_name,
                    "date": pub_date,
                    "summary": summary,
                    "sentiment": sentiment,
                    "tickers": mentioned,
                })
                entry_count += 1

            feed_status[source_name] = {"ok": entry_count > 0, "count": entry_count}
        except Exception:
            feed_status[source_name] = {"ok": False, "count": 0}

    articles.sort(key=lambda a: a["date"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)

    # Deduplicate by title
    seen_titles = set()
    unique = []
    for article in articles:
        title_lower = article["title"].lower().strip()
        if title_lower not in seen_titles:
            seen_titles.add(title_lower)
            unique.append(article)

    return unique, feed_status


def match_companies(article, selected_companies):
    """Check if an article mentions any of the selected companies."""
    searchable = article["title"] + " " + article["summary"]
    for company in selected_companies:
        pattern = COMPANY_PATTERNS.get(company)
        if pattern and pattern.search(searchable):
            return True
    return False


def get_mention_counts(articles):
    """Count how many articles mention each company. Stored in session_state for Stocks page."""
    counts = {}
    for name in all_tickers:
        count = 0
        pattern = COMPANY_PATTERNS.get(name)
        if not pattern:
            continue
        for article in articles:
            searchable = article["title"] + " " + article["summary"]
            if pattern.search(searchable):
                    count += 1
                    break  # count each article once per company
        if count > 0:
            counts[name] = count
    return counts


# ── Page header ──────────────────────────────────────────────────────────────

title_col, refresh_col = st.columns([4, 1])
title_col.title("📰 Shipping News")
if refresh_col.button("🔄 Refresh", use_container_width=True):
    st.cache_data.clear()
    st.rerun()

st.caption(f"Last fetched {datetime.now(timezone.utc).strftime('%d %b %Y, %H:%M UTC')}")

# ── Filters ──────────────────────────────────────────────────────────────────

filter_col1, filter_col2 = st.columns([2, 1])

with filter_col1:
    search_query = st.text_input("🔍 Search headlines", placeholder="e.g. tanker, Maersk, BDI...")

with filter_col2:
    source_options = ["All Sources"] + list(RSS_FEEDS.keys())
    selected_source = st.selectbox("Source", source_options)

# Sector quick-select buttons
sector_col, clear_col = st.columns([4, 1])
with sector_col:
    st.caption("Filter by sector")
    selected_sector = st.pills(
        "Sector filter",
        list(sectors.keys()),
        label_visibility="collapsed",
        key="news_sector_filter",
    )

# Company filter — pre-select companies if a sector is chosen
if selected_sector:
    default_companies = sector_companies[selected_sector]
else:
    default_companies = None

st.caption("Filter by company")
company_filter = st.pills(
    "Company filter",
    list(all_tickers.keys()),
    default=default_companies,
    selection_mode="multi",
    label_visibility="collapsed",
    key="news_company_filter",
)

# ── Fetch and display ────────────────────────────────────────────────────────

articles, feed_status = fetch_all_feeds()

# Store mention counts in session_state for the Stocks page to use
if articles:
    st.session_state.news_mentions = get_mention_counts(articles)

if not articles:
    st.warning("No articles could be fetched. Check your internet connection or try refreshing.")
else:
    # Apply filters
    filtered = articles

    if selected_source and selected_source != "All Sources":
        filtered = [a for a in filtered if a["source"] == selected_source]

    if search_query:
        query_lower = search_query.lower()
        filtered = [a for a in filtered if query_lower in (a["title"] + " " + a["summary"]).lower()]

    if company_filter:
        filtered = [a for a in filtered if match_companies(a, company_filter)]

    # Show count
    st.caption(f"Showing {len(filtered)} article{'s' if len(filtered) != 1 else ''}")

    if not filtered:
        st.info("No articles match your filters. Try broadening your search.")
    else:
        # Display articles (paginated)
        PAGE_SIZE = 20
        total_pages = max(1, (len(filtered) + PAGE_SIZE - 1) // PAGE_SIZE)

        if "news_page" not in st.session_state:
            st.session_state.news_page = 0

        start = st.session_state.news_page * PAGE_SIZE
        end = start + PAGE_SIZE
        page_articles = filtered[start:end]

        for article in page_articles:
            date_str = article["date"].strftime("%d %b %Y, %H:%M") if article["date"] else "Unknown date"
            badge = sentiment_badge(article["sentiment"])
            ticker_tags = "  ".join(f"`${t}`" for t in article.get("tickers", []))
            title_line = f"**[{article['title']}]({article['link']})**"
            if badge:
                title_line += f"  {badge}"
            if ticker_tags:
                title_line += f"  {ticker_tags}"
            st.markdown(title_line)
            st.caption(f"{article['source']}  ·  {date_str}")
            if article["summary"]:
                st.markdown(f"<small>{article['summary']}</small>", unsafe_allow_html=True)
            st.divider()

        # Pagination controls
        if total_pages > 1:
            prev_col, page_col, next_col = st.columns([1, 2, 1])
            with prev_col:
                if st.button("← Previous", disabled=st.session_state.news_page == 0):
                    st.session_state.news_page -= 1
                    st.rerun()
            with page_col:
                st.markdown(f"<center>Page {st.session_state.news_page + 1} of {total_pages}</center>",
                            unsafe_allow_html=True)
            with next_col:
                if st.button("Next →", disabled=st.session_state.news_page >= total_pages - 1):
                    st.session_state.news_page += 1
                    st.rerun()

# ── Feed health status ───────────────────────────────────────────────────────

active_feeds = sum(1 for s in feed_status.values() if s["ok"])
total_feeds = len(RSS_FEEDS)

st.divider()
with st.expander(f"📡 Feed Status — {active_feeds}/{total_feeds} active"):
    for source_name, status in feed_status.items():
        if status["ok"]:
            st.markdown(f"✅ **{source_name}** — {status['count']} articles")
        else:
            st.markdown(f"❌ **{source_name}** — no articles returned")

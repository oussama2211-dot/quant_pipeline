"""
scrapers/news_scraper.py — Real-time macro news via RSS + NewsAPI
Sources: Reuters, Bloomberg (RSS), FT, CNBC, ForexLive
"""
import asyncio
import aiohttp
import feedparser
from datetime import datetime, timezone
from typing import Optional
from core.config import CFG, STATE

RSS_FEEDS = {
    "Reuters FX":       "https://feeds.reuters.com/reuters/businessNews",
    "CNBC Economy":     "https://www.cnbc.com/id/20910258/device/rss/rss.html",
    "FXStreet":         "https://www.fxstreet.com/rss/news",
    "ForexLive":        "https://www.forexlive.com/feed/news",
    "Investing.com":    "https://www.investing.com/rss/news_14.rss",
    "MarketWatch FX":   "https://feeds.marketwatch.com/marketwatch/realtimeheadlines/",
}

MACRO_KEYWORDS = [
    "fed", "fomc", "powell", "rate", "inflation", "cpi", "pce",
    "dollar", "usd", "dxy", "yield", "treasury", "gdp",
    "employment", "nfp", "jobs", "recession", "tariff",
    "ecb", "boj", "boe", "central bank", "monetary",
    "risk-off", "risk-on", "vix", "sell-off", "rally",
]

SENTIMENT_WORDS = {
    "bullish": ["rally", "surge", "rise", "gain", "strong", "hawkish", "beat", "above"],
    "bearish": ["fall", "drop", "weak", "miss", "below", "dovish", "cut", "recession", "fear"],
}


def score_sentiment(title: str, summary: str) -> tuple[str, float]:
    text  = (title + " " + summary).lower()
    bull  = sum(1 for w in SENTIMENT_WORDS["bullish"] if w in text)
    bear  = sum(1 for w in SENTIMENT_WORDS["bearish"] if w in text)
    total = bull + bear
    if total == 0:
        return "neutral", 0.5
    score = bull / total
    if score >= 0.6:
        return "bullish", score
    elif score <= 0.4:
        return "bearish", 1 - score
    return "neutral", 0.5


def is_macro_relevant(title: str, summary: str = "") -> bool:
    text = (title + " " + summary).lower()
    return any(kw in text for kw in MACRO_KEYWORDS)


async def fetch_feed(session: aiohttp.ClientSession, name: str, url: str) -> list:
    items = []
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
            if resp.status != 200:
                return []
            text = await resp.text()

        feed = feedparser.parse(text)
        for entry in feed.entries[:10]:
            title   = getattr(entry, "title", "")
            summary = getattr(entry, "summary", "")
            link    = getattr(entry, "link", "")

            if not is_macro_relevant(title, summary):
                continue

            sentiment, score = score_sentiment(title, summary)
            published = getattr(entry, "published", datetime.now(timezone.utc).isoformat())

            items.append({
                "source":    name,
                "title":     title[:200],
                "summary":   summary[:300],
                "url":       link,
                "sentiment": sentiment,
                "score":     round(score, 2),
                "published": str(published),
                "fetched_at": datetime.now(timezone.utc).isoformat(),
            })

    except Exception as e:
        pass  # silent — don't break pipeline

    return items


async def scrape_news() -> list:
    """جلب أخبار macro من كل المصادر بشكل متوازي"""
    all_items = []

    async with aiohttp.ClientSession(
        headers={"User-Agent": "Mozilla/5.0 USDBASE/1.0"}
    ) as session:
        tasks = [fetch_feed(session, name, url) for name, url in RSS_FEEDS.items()]
        results = await asyncio.gather(*tasks, return_exceptions=True)

    for result in results:
        if isinstance(result, list):
            all_items.extend(result)

    # Sort by relevance (sentiment score deviation from 0.5 = more opinionated)
    all_items.sort(key=lambda x: abs(x["score"] - 0.5), reverse=True)

    # Deduplicate by title similarity
    seen  = set()
    dedup = []
    for item in all_items:
        key = item["title"][:60].lower()
        if key not in seen:
            seen.add(key)
            dedup.append(item)

    top = dedup[:20]

    # Cache في Redis
    try:
        STATE.set_news(top)
    except Exception:
        pass

    bullish = sum(1 for i in top if i["sentiment"] == "bullish")
    bearish = sum(1 for i in top if i["sentiment"] == "bearish")
    print(f"      [News] ✅ {len(top)} items | 🟢{bullish} 🔴{bearish}")
    return top


def get_news_sentiment_bias(news: list) -> dict:
    """تحويل الأخبار إلى bias للـ signal"""
    if not news:
        return {"bias": "neutral", "score": 0.5, "count": 0}

    scores = [n["score"] if n["sentiment"] == "bullish" else 1 - n["score"] for n in news]
    avg    = sum(scores) / len(scores)

    if avg >= 0.6:
        bias = "bullish"
    elif avg <= 0.4:
        bias = "bearish"
    else:
        bias = "neutral"

    return {
        "bias":     bias,
        "score":    round(avg, 3),
        "count":    len(news),
        "bullish":  sum(1 for n in news if n["sentiment"] == "bullish"),
        "bearish":  sum(1 for n in news if n["sentiment"] == "bearish"),
        "top_headline": news[0]["title"] if news else "",
    }


if __name__ == "__main__":
    import asyncio
    news = asyncio.run(scrape_news())
    for n in news[:5]:
        print(f"[{n['sentiment'].upper():7}] {n['source']:15} {n['title'][:70]}")

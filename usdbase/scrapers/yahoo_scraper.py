"""
yahoo_scraper.py — Yahoo Finance
بدون API key — بدون Gemini — مجاني 100%
يجلب: Forex, Stocks, Commodities, VIX, Bonds
"""

import asyncio
import httpx
from datetime import datetime
from core.config import CFG

# كل الرموز التي نحتاجها
YAHOO_SYMBOLS = {
    # Forex — أزواج العملات
    "EURUSD=X":  {"indicator": "EUR_USD",     "weight": 9, "group": "forex"},
    "USDJPY=X":  {"indicator": "USD_JPY",     "weight": 8, "group": "forex"},
    "GBPUSD=X":  {"indicator": "GBP_USD",     "weight": 7, "group": "forex"},
    "USDCHF=X":  {"indicator": "USD_CHF",     "weight": 6, "group": "forex"},
    "AUDUSD=X":  {"indicator": "AUD_USD",     "weight": 6, "group": "forex"},
    "DX-Y.NYB":  {"indicator": "DXY_INDEX",   "weight": 10, "group": "forex"},
    # Stocks
    "^GSPC":     {"indicator": "SP500",       "weight": 8, "group": "stocks"},
    "^NDX":      {"indicator": "NASDAQ100",   "weight": 7, "group": "stocks"},
    "^DJI":      {"indicator": "DOW_JONES",   "weight": 6, "group": "stocks"},
    # Volatility
    "^VIX":      {"indicator": "VIX_SPOT",    "weight": 9, "group": "volatility"},
    "^MOVE":     {"indicator": "MOVE_INDEX",  "weight": 7, "group": "volatility"},
    # Commodities
    "GC=F":      {"indicator": "GOLD_FUTURES","weight": 8, "group": "commodities"},
    "CL=F":      {"indicator": "OIL_FUTURES", "weight": 7, "group": "commodities"},
    "SI=F":      {"indicator": "SILVER",      "weight": 5, "group": "commodities"},
    # Bonds
    "^TNX":      {"indicator": "US_10Y_RATE", "weight": 9, "group": "bonds"},
    "^TYX":      {"indicator": "US_30Y_RATE", "weight": 7, "group": "bonds"},
    "^FVX":      {"indicator": "US_5Y_RATE",  "weight": 7, "group": "bonds"},
}

BASE_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"


async def fetch_yahoo(client: httpx.AsyncClient, symbol: str) -> dict:
    """يجلب آخر سعر من Yahoo Finance"""
    try:
        url  = BASE_URL.format(symbol=symbol)
        resp = await client.get(url, params={
            "interval": "1d",
            "range":    "5d",
        }, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        }, timeout=15)

        data   = resp.json()
        result = data["chart"]["result"][0]
        meta   = result["meta"]

        price    = meta.get("regularMarketPrice")
        prev     = meta.get("previousClose") or meta.get("chartPreviousClose")
        date_ts  = meta.get("regularMarketTime", 0)
        date_str = datetime.fromtimestamp(date_ts).strftime("%Y-%m-%d") if date_ts else datetime.now().strftime("%Y-%m-%d")

        if price is None:
            return None

        change     = round(price - prev, 4)    if prev else None
        change_pct = round((price - prev) / prev * 100, 2) if prev else None

        return {
            "date":       date_str,
            "value":      round(price, 4),
            "previous":   round(prev, 4) if prev else None,
            "change":     change,
            "change_pct": change_pct,
        }
    except Exception as e:
        return None


async def scrape_yahoo(builder):
    """يجلب كل الأسعار من Yahoo بشكل متوازي"""
    print(f"[YAHOO] جلب {len(YAHOO_SYMBOLS)} رمز من Yahoo Finance...")

    async with httpx.AsyncClient() as client:
        results = await asyncio.gather(
            *[fetch_yahoo(client, sym) for sym in YAHOO_SYMBOLS],
            return_exceptions=True
        )

    success = 0
    for symbol, result in zip(YAHOO_SYMBOLS.keys(), results):
        info = YAHOO_SYMBOLS[symbol]
        if isinstance(result, Exception) or result is None:
            print(f"      [YAHOO] ✗ {info['indicator']}")
            continue

        builder.insert({
            "date":       result["date"],
            "indicator":  info["indicator"],
            "value":      result["value"],
            "source":     "YAHOO_FINANCE",
            "weight":     info["weight"],
            "extra_data": {
                "symbol":     symbol,
                "group":      info["group"],
                "previous":   result.get("previous"),
                "change":     result.get("change"),
                "change_pct": result.get("change_pct"),
            },
        })
        pct_str = f"({result['change_pct']:+.2f}%)" if result.get("change_pct") else ""
        print(f"      [YAHOO] ✓ {info['indicator']}: {result['value']} {pct_str}")
        success += 1

    print(f"[YAHOO] ✅ {success}/{len(YAHOO_SYMBOLS)} رمز")
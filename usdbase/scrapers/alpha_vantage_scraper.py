"""
alpha_vantage_scraper.py — Alpha Vantage API
مجاني: 25 request/day (free tier)
يجلب: Economic Indicators + Forex + News Sentiment
"""

import asyncio
import os
import httpx
from datetime import datetime
from core.config import CFG

AV_KEY   = CFG.av_key
BASE_URL = "https://www.alphavantage.co/query"

# Economic indicators من Alpha Vantage
AV_INDICATORS = {
    # Macro
    "REAL_GDP":              {"weight": 8,  "indicator": "AV_REAL_GDP",        "group": "growth"},
    "REAL_GDP_PER_CAPITA":   {"weight": 6,  "indicator": "AV_GDP_PER_CAPITA",  "group": "growth"},
    "CPI":                   {"weight": 9,  "indicator": "AV_CPI",             "group": "inflation"},
    "INFLATION":             {"weight": 9,  "indicator": "AV_INFLATION_YOY",   "group": "inflation"},
    "RETAIL_SALES":          {"weight": 7,  "indicator": "AV_RETAIL_SALES",    "group": "growth"},
    "DURABLES":              {"weight": 6,  "indicator": "AV_DURABLES",        "group": "growth"},
    "UNEMPLOYMENT":          {"weight": 8,  "indicator": "AV_UNEMPLOYMENT",    "group": "growth"},
    "NONFARM_PAYROLL":       {"weight": 9,  "indicator": "AV_NFP",             "group": "growth"},
    "FEDERAL_FUNDS_RATE":    {"weight": 10, "indicator": "AV_FED_RATE",        "group": "monetary"},
    "TREASURY_YIELD":        {"weight": 9,  "indicator": "AV_TREASURY_10Y",    "group": "monetary"},
}

# Forex rates
AV_FOREX = {
    "EUR": {"indicator": "AV_EUR_USD", "weight": 9},
    "JPY": {"indicator": "AV_USD_JPY", "weight": 8},
    "GBP": {"indicator": "AV_GBP_USD", "weight": 7},
}


async def fetch_indicator(client: httpx.AsyncClient, function: str) -> dict:
    """يجلب مؤشر اقتصادي من Alpha Vantage"""
    try:
        resp = await client.get(BASE_URL, params={
            "function": function,
            "apikey":   AV_KEY,
        }, timeout=20)

        data = resp.json()

        if "Note" in data:
            return {"rate_limit": True}

        if "Information" in data:
            return {"rate_limit": True}

        # استخراج آخر قيمة
        points = data.get("data", [])
        if not points:
            return None

        latest   = points[0]
        previous = points[1] if len(points) > 1 else None

        value = float(latest.get("value", 0))
        prev  = float(previous.get("value", 0)) if previous else None
        chg   = round(value - prev, 4) if prev else None

        return {
            "date":     latest.get("date", datetime.now().strftime("%Y-%m-%d")),
            "value":    value,
            "previous": prev,
            "change":   chg,
        }
    except Exception:
        return None


async def fetch_forex(client: httpx.AsyncClient, from_currency: str) -> dict:
    """يجلب سعر صرف من Alpha Vantage"""
    try:
        to_currency = "JPY" if from_currency == "JPY" else "USD"
        from_curr   = "USD" if from_currency == "JPY" else from_currency

        resp = await client.get(BASE_URL, params={
            "function":      "CURRENCY_EXCHANGE_RATE",
            "from_currency": from_curr,
            "to_currency":   to_currency,
            "apikey":        AV_KEY,
        }, timeout=15)

        data = resp.json()
        info = data.get("Realtime Currency Exchange Rate", {})

        if not info:
            return None

        return {
            "date":  datetime.now().strftime("%Y-%m-%d"),
            "value": float(info.get("5. Exchange Rate", 0)),
        }
    except Exception:
        return None


async def scrape_alpha_vantage(builder):
    """يجلب كل البيانات من Alpha Vantage"""
    if not AV_KEY:
        print("[AV] ⚠️  ALPHA_VANTAGE_KEY مفقود في .env")
        print("[AV] احصل على مفتاح مجاني: https://www.alphavantage.co/support/#api-key")
        return

    print(f"[AV] جلب {len(AV_INDICATORS)} مؤشر من Alpha Vantage...")

    # نجلب واحداً تلو الآخر لتجنب rate limit (25/day)
    async with httpx.AsyncClient() as client:

        # Economic indicators
        ind_success = 0
        for function, info in AV_INDICATORS.items():
            result = await fetch_indicator(client, function)

            if result is None:
                print(f"      [AV] ✗ {info['indicator']}")
                continue

            if result.get("rate_limit"):
                print(f"      [AV] ⚠️  Rate limit reached — {ind_success} fetched")
                break

            builder.insert({
                "date":       result["date"],
                "indicator":  info["indicator"],
                "value":      result["value"],
                "source":     "ALPHA_VANTAGE",
                "weight":     info["weight"],
                "extra_data": {
                    "function": function,
                    "group":    info["group"],
                    "previous": result.get("previous"),
                    "change":   result.get("change"),
                },
            })
            print(f"      [AV] ✓ {info['indicator']}: {result['value']}")
            ind_success += 1

            # انتظر 12 ثانية بين كل طلب (25 request/day = 1 كل 12 ثانية)
            await asyncio.sleep(12)

        # Forex rates
        print(f"[AV] جلب Forex rates...")
        fx_success = 0
        for currency, info in AV_FOREX.items():
            result = await fetch_forex(client, currency)
            if result:
                builder.insert({
                    "date":       result["date"],
                    "indicator":  info["indicator"],
                    "value":      result["value"],
                    "source":     "ALPHA_VANTAGE",
                    "weight":     info["weight"],
                    "extra_data": {"currency_pair": currency},
                })
                print(f"      [AV] ✓ {info['indicator']}: {result['value']}")
                fx_success += 1
                await asyncio.sleep(12)

    print(f"[AV] ✅ {ind_success} indicators + {fx_success} forex rates")
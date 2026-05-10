"""
fred_scraper.py — FRED API مباشرة
مجاني 100% — 120,000 request/day
بدون Gemini — بدون rate limits
"""

import asyncio
import os
import httpx
from datetime import datetime
from core.config import CFG

FRED_API_KEY = CFG.fred_key
BASE_URL     = "https://api.stlouisfed.org/fred/series/observations"

FRED_SERIES = {
    # السياسة النقدية — weight 10
    "FEDFUNDS":           {"weight": 10, "indicator": "FED_FUNDS_RATE",    "group": "monetary_policy"},
    "WALCL":              {"weight": 8,  "indicator": "FED_BALANCE_SHEET", "group": "monetary_policy"},
    "T10Y2Y":             {"weight": 9,  "indicator": "YIELD_CURVE",       "group": "monetary_policy"},
    "DGS10":              {"weight": 9,  "indicator": "US_10Y_YIELD",       "group": "monetary_policy"},
    "DGS2":               {"weight": 8,  "indicator": "US_2Y_YIELD",        "group": "monetary_policy"},
    # التضخم — weight 9-10
    "CPIAUCSL":           {"weight": 9,  "indicator": "CPI",                "group": "inflation"},
    "PCEPILFE":           {"weight": 10, "indicator": "CORE_PCE",           "group": "inflation"},
    "PPIACO":             {"weight": 7,  "indicator": "PPI",                "group": "inflation"},
    "T5YIE":              {"weight": 8,  "indicator": "BREAKEVEN_5Y",       "group": "inflation"},
    # النمو — weight 8-9
    "GDP":                {"weight": 8,  "indicator": "GDP",                "group": "growth"},
    "UNRATE":             {"weight": 8,  "indicator": "UNEMPLOYMENT",       "group": "growth"},
    "PAYEMS":             {"weight": 9,  "indicator": "NFP_JOBS",           "group": "growth"},
    "RSAFS":              {"weight": 7,  "indicator": "RETAIL_SALES",       "group": "growth"},
    "HOUST":              {"weight": 5,  "indicator": "HOUSING_STARTS",     "group": "growth"},
    # السيولة — weight 7-8
    "M2SL":               {"weight": 7,  "indicator": "M2_MONEY",           "group": "liquidity"},
    "RRPONTSYD":          {"weight": 7,  "indicator": "OVERNIGHT_RRP",      "group": "liquidity"},
    "BAMLH0A0HYM2":       {"weight": 7,  "indicator": "HY_CREDIT_SPREAD",   "group": "liquidity"},
    # السوق — weight 6-8
    "VIXCLS":             {"weight": 8,  "indicator": "VIX",                "group": "market"},
    "GOLDAMGBD228NLBM":   {"weight": 7,  "indicator": "GOLD_PRICE",         "group": "market"},
    "DCOILWTICO":         {"weight": 6,  "indicator": "OIL_WTI",            "group": "market"},
}


async def fetch_series(client: httpx.AsyncClient, series_id: str) -> dict:
    """يجلب آخر قيمتين من FRED API"""
    try:
        resp = await client.get(BASE_URL, params={
            "series_id":  series_id,
            "api_key":    FRED_API_KEY,
            "file_type":  "json",
            "sort_order": "desc",
            "limit":      2,
        }, timeout=15)

        obs = resp.json().get("observations", [])
        if not obs:
            return None

        latest   = obs[0]
        previous = obs[1] if len(obs) > 1 else None

        value = float(latest["value"]) if latest["value"] != "." else None
        if value is None:
            return None

        prev_val = None
        change   = None
        if previous and previous["value"] != ".":
            prev_val = float(previous["value"])
            change   = round(value - prev_val, 4)

        return {
            "date":     latest["date"],
            "value":    value,
            "previous": prev_val,
            "change":   change,
        }
    except Exception as e:
        return None


async def scrape_all_fred(builder):
    """يجلب كل 20 series بشكل متوازي — بدون Gemini"""
    if not FRED_API_KEY:
        print("[FRED] ⚠️  FRED_API_KEY مفقود في .env")
        print("[FRED] احصل على مفتاح مجاني: https://fred.stlouisfed.org/docs/api/api_key.html")
        return

    print(f"[FRED] جلب {len(FRED_SERIES)} series من FRED API...")

    async with httpx.AsyncClient() as client:
        results = await asyncio.gather(
            *[fetch_series(client, sid) for sid in FRED_SERIES],
            return_exceptions=True
        )

    success = 0
    for series_id, result in zip(FRED_SERIES.keys(), results):
        info = FRED_SERIES[series_id]
        if isinstance(result, Exception) or result is None:
            print(f"      [FRED] ✗ {info['indicator']}")
            continue

        builder.insert({
            "date":       result["date"],
            "indicator":  info["indicator"],
            "value":      result["value"],
            "source":     "FRED_API",
            "weight":     info["weight"],
            "extra_data": {
                "series_id": series_id,
                "group":     info["group"],
                "previous":  result.get("previous"),
                "change":    result.get("change"),
            },
        })
        change_str = f"(Δ{result['change']:+.3f})" if result.get("change") else ""
        print(f"      [FRED] ✓ {info['indicator']}: {result['value']} {change_str}")
        success += 1

    print(f"[FRED] ✅ {success}/{len(FRED_SERIES)} series")
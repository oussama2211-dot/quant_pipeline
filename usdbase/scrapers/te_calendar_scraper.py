"""
te_calendar_scraper.py — Trading Economics Economic Calendar
Uses google.genai (new SDK) + Crawl4AI
"""

import asyncio
import re
import json
import os
from datetime import datetime
from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig
from core.llm    import LLM
from core.config import CFG

CALENDAR_URL = "https://tradingeconomics.com/united-states/calendar"

PROMPT = """
Extract today's high-impact economic events from this calendar page.
Return ONLY valid JSON, no markdown:
{
  "events": [
    {
      "event":    "string",
      "actual":   "string",
      "forecast": "string",
      "previous": "string",
      "date":     "YYYY-MM-DD",
      "time":     "HH:MM",
      "impact":   "High | Medium | Low"
    }
  ]
}
Focus on High impact events only. Include all available fields.
"""


async def scrape_calendar(builder):
    """Scrapes economic calendar and inserts high-impact events."""
    print("[TE Calendar] Scraping today's economic events...")

    try:
        async with AsyncWebCrawler(config=BrowserConfig(headless=True)) as crawler:
            result = await crawler.arun(
                url=CALENDAR_URL,
                config=CrawlerRunConfig(
                    word_count_threshold=20,
                    wait_for="css:table",
                )
            )

            if not result.success:
                print("[TE Calendar] ✗ Crawl failed — site may have blocked scraper.")
                return

            # Extract with Qwen (via Ollama)
            try:
                data = LLM.call_json(f"{PROMPT}\n\nCONTENT:\n{result.markdown[:5000]}", max_tokens=1000)
            except Exception as e:
                print(f"[TE Calendar] ✗ LLM extraction failed: {e}")
                return

            events = data.get("events", [])

            inserted = 0
            for ev in events:
                # Only insert High impact events
                if ev.get("impact", "").lower() != "high":
                    continue

                # Parse actual value safely
                try:
                    val = float(
                        str(ev.get("actual", ""))
                        .replace("%", "")
                        .replace("K", "")
                        .replace("M", "")
                        .replace(",", "")
                        .strip()
                    )
                except:
                    val = None

                # Parse surprise (actual vs forecast)
                try:
                    surprise = float(str(ev.get("actual","")).replace("%","")) - \
                               float(str(ev.get("forecast","")).replace("%",""))
                except:
                    surprise = None

                builder.insert({
                    "date":       ev.get("date", datetime.now().strftime("%Y-%m-%d")),
                    "indicator":  f"CAL_{ev.get('event','UNK').upper().replace(' ','_')}",
                    "value":      val,
                    "source":     "TE_CALENDAR",
                    "weight":     10,  # High impact = weight 10
                    "extra_data": {
                        "event":    ev.get("event"),
                        "forecast": ev.get("forecast"),
                        "previous": ev.get("previous"),
                        "surprise": surprise,
                        "time":     ev.get("time"),
                    },
                })
                inserted += 1

            print(f"      [TE Calendar] ✓ Inserted {inserted} high-impact events.")

    except json.JSONDecodeError:
        print("[TE Calendar] ✗ JSON parse failed — Gemini returned invalid format.")
    except Exception as e:
        print(f"[TE Calendar] ✗ Error: {e}")
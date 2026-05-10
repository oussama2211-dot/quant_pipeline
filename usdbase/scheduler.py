"""
scheduler.py — Production APScheduler
كل 5 دقائق: أخبار | كل 15 دقيقة: بيانات + signal | كل ساعة: تقرير كامل
"""
import asyncio
import logging
import time
from datetime import datetime
from pathlib import Path

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.interval   import IntervalTrigger
from apscheduler.events               import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED

from core.config       import CFG, STATE
from core.llm          import LLM
from core.dataset_builder   import QuantDatasetBuilder
from scrapers.fred_scraper      import scrape_all_fred
from scrapers.yahoo_scraper     import scrape_yahoo
from scrapers.alpha_vantage_scraper import scrape_alpha_vantage
from scrapers.te_calendar_scraper   import scrape_calendar
from scrapers.news_scraper  import scrape_news
from agents.trading_agent   import AGENT

# ── Logging ───────────────────────────────────────────────────────────────────
Path(CFG.logs_dir).mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(f"{CFG.logs_dir}/scheduler.log"),
        logging.StreamHandler(),
    ]
)
log = logging.getLogger("scheduler")

# ── Shared state ──────────────────────────────────────────────────────────────
_builder: QuantDatasetBuilder = None
_last_signal = None


def get_builder() -> QuantDatasetBuilder:
    global _builder
    if _builder is None:
        _builder = QuantDatasetBuilder(CFG.db_path)
    return _builder


# ── Jobs ──────────────────────────────────────────────────────────────────────

def job_news():
    """كل 5 دقائق — جلب أخبار macro"""
    try:
        log.info("▶ [News] Fetching...")
        news = asyncio.run(scrape_news())
        STATE.heartbeat("news")
        log.info(f"✅ [News] {len(news)} items")
    except Exception as e:
        log.error(f"✗ [News] {e}")


def job_data():
    """كل 15 دقيقة — جلب بيانات FRED + Yahoo"""
    try:
        log.info("▶ [Data] Fetching market data (FRED + Yahoo)...")
        builder = get_builder()
        asyncio.run(scrape_all_fred(builder))
        asyncio.run(scrape_yahoo(builder))
        
        # Export for backtesting/analysis
        builder.export_parquet()
        
        count = builder.count()
        STATE.heartbeat("data")
        log.info(f"✅ [Data] DB rows: {count}")
    except Exception as e:
        log.error(f"✗ [Data] {e}")


def job_alpha_vantage():
    """كل ساعة — جلب بيانات Alpha Vantage (بسبب rate limit)"""
    try:
        log.info("▶ [AV] Fetching Alpha Vantage indicators...")
        builder = get_builder()
        asyncio.run(scrape_alpha_vantage(builder))
        STATE.heartbeat("alpha_vantage")
    except Exception as e:
        log.error(f"✗ [AV] {e}")


def job_calendar():
    """كل 4 ساعات — جلب Economic Calendar"""
    try:
        log.info("▶ [Calendar] Fetching TE Calendar...")
        builder = get_builder()
        asyncio.run(scrape_calendar(builder))
        STATE.heartbeat("calendar")
    except Exception as e:
        log.error(f"✗ [Calendar] {e}")


def job_signal():
    """كل 15 دقيقة — تحليل Signal"""
    global _last_signal
    try:
        log.info("▶ [Signal] Analyzing...")
        builder = get_builder()
        summary = builder.get_latest_summary()
        news    = STATE.get_news() or []

        if summary.get("total_sources", 0) == 0:
            log.warning("⚠️  [Signal] No data yet")
            return

        signal = AGENT.analyze(summary, news)
        _last_signal = signal

        sig = signal.get("signal", "N/A")
        con = signal.get("conviction", 0)
        reg = signal.get("regime", "N/A")
        log.info(f"✅ [Signal] USD {sig} ({con}/10) | {reg}")

        # Alert إذا تغير الـ signal
        prev = STATE.get_signal()
        if prev and prev.get("signal") != sig:
            STATE.push_alert({
                "type":      "SIGNAL_CHANGE",
                "from":      prev.get("signal"),
                "to":        sig,
                "conviction": con,
                "timestamp": datetime.now().isoformat(),
            })
            log.warning(f"🔔 SIGNAL CHANGE: {prev.get('signal')} → {sig}")

        STATE.heartbeat("signal")

    except Exception as e:
        log.error(f"✗ [Signal] {e}")


def job_report():
    """كل ساعة — تقرير كامل"""
    try:
        log.info("▶ [Report] Generating full report...")
        builder = get_builder()
        summary = builder.get_latest_summary()

        if not _last_signal:
            log.warning("⚠️  [Report] No signal yet")
            return

        # Generate with LLM
        today  = datetime.now().strftime("%Y-%m-%d")
        sig    = _last_signal.get("signal", "NEUTRAL")
        con    = _last_signal.get("conviction", 0)
        reg    = _last_signal.get("regime", "UNKNOWN")
        news   = STATE.get_news() or []
        top_headlines = "\n".join(f"- {n['title']}" for n in news[:5])

        prompt = (
            f"Write a professional macro trading report.\n"
            f"DATE: {today} | SIGNAL: USD {sig} | CONVICTION: {con}/10 | REGIME: {reg}\n"
            f"TOP NEWS:\n{top_headlines}\n"
            f"RULES: {', '.join(_last_signal.get('rules_triggered',[])[:3])}\n\n"
            f"# USDBASE Report — {today}\n"
            f"## Signal: USD {sig} | Conviction {con}/10\n"
            f"## Summary\n"
            f"## Key Drivers\n"
            f"## Trade Ideas\n"
            f"| Pair | Direction | Reason |\n"
            f"|------|-----------|--------|\n"
            f"## Risks\n"
        )

        try:
            report = LLM.call(prompt, max_tokens=1000, timeout=120)
            if len(report) < 150:
                raise ValueError("Too short")
        except Exception:
            # Static fallback
            trades = "\n".join(
                f"| {t['pair']} | {t['direction']} | {t['reason']} |"
                for t in _last_signal.get("trade_ideas", [])
            )
            report = (
                f"# USDBASE Report — {today}\n"
                f"## Signal: USD {sig} | Conviction {con}/10 | Regime: {reg}\n\n"
                f"## Summary\n{_last_signal.get('llm_reasoning','Rules-based analysis.')}\n\n"
                f"## Key Drivers\n" +
                "\n".join(f"- {r}" for r in _last_signal.get("rules_triggered", [])) +
                f"\n\n## Trade Ideas\n| Pair | Direction | Reason |\n|------|-----------|--------|\n{trades}\n\n"
                f"## Risks\n" +
                "\n".join(f"- {r}" for r in _last_signal.get("risk_notes", []))
            )

        Path(CFG.reports_dir).mkdir(parents=True, exist_ok=True)
        path    = Path(CFG.reports_dir) / f"macro_report_{today}.md"
        latest  = Path(CFG.reports_dir) / "latest_report.md"
        path.write_text(report, encoding="utf-8")
        latest.write_text(report, encoding="utf-8")

        log.info(f"✅ [Report] Saved {len(report)} chars → {path}")
        STATE.heartbeat("report")

    except Exception as e:
        log.error(f"✗ [Report] {e}")


def on_job_error(event):
    log.error(f"❌ Job {event.job_id} crashed: {event.exception}")


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    log.info("=" * 60)
    log.info(f"🚀 USDBASE SCHEDULER — {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    log.info("=" * 60)

    # Run immediately on start
    log.info("▶ Initial data fetch...")
    job_data()
    job_news()
    job_alpha_vantage()
    job_calendar()
    job_signal()
    job_report()

    # Schedule
    scheduler = BlockingScheduler(timezone="UTC")
    scheduler.add_listener(on_job_error, EVENT_JOB_ERROR)

    scheduler.add_job(job_news,   IntervalTrigger(minutes=CFG.news_interval),
                      id="news",   name="News Scraper",  misfire_grace_time=60)
    scheduler.add_job(job_data,   IntervalTrigger(minutes=CFG.data_interval),
                      id="data",   name="Data Scraper",  misfire_grace_time=120)
    scheduler.add_job(job_alpha_vantage, IntervalTrigger(hours=1),
                      id="av",     name="Alpha Vantage", misfire_grace_time=300)
    scheduler.add_job(job_calendar, IntervalTrigger(hours=4),
                      id="cal",    name="Calendar",      misfire_grace_time=300)
    scheduler.add_job(job_signal, IntervalTrigger(minutes=CFG.signal_interval),
                      id="signal", name="Signal Agent",  misfire_grace_time=120)
    scheduler.add_job(job_report, IntervalTrigger(minutes=CFG.report_interval),
                      id="report", name="Report Builder", misfire_grace_time=300)

    log.info(f"📅 Schedule: news={CFG.news_interval}m | data={CFG.data_interval}m | "
             f"av=1h | cal=4h | signal={CFG.signal_interval}m | report={CFG.report_interval}m")
    log.info("▶ Scheduler running... Ctrl+C to stop\n")

    try:
        scheduler.start()
    except KeyboardInterrupt:
        log.info("⛔ Stopped")
        scheduler.shutdown()


if __name__ == "__main__":
    main()
